from src.local_search.framework.base_alg import BaseAlg
from src.local_search.construction.constructor import polygon_area_descending, offset_polygon_area_descending, \
    rectangular_area_descending, rectangular_diagonal_descending, rectangular_residual_area_descending
from src.local_search.improvement.perturb import single_shuffle
from src.local_search.improvement.swap import swap_two_shapes, reverse_swap_two_shapes
from src.local_search.domain.solution import Solution
from src.geometry.nfp_generator import generate_nfp, generate_nfp_pool
from src.geometry.rotate import rotate_180_3d, rotate_180_shift_3d, change_degree
from src.domain.problem import Problem
from src.output_handler.drawer import draw_two_polygons

from collections import deque
from itertools import combinations_with_replacement, product, permutations
from copy import deepcopy, copy
from random import randint
import random
from typing import Union
import logging
import os
import multiprocessing
from multiprocessing import Pool
import ujson


def _random_shuffle(problem: Problem):
    """随机排序"""
    import random as _r
    keys = list(problem.shapes.keys())
    _r.shuffle(keys)
    return keys


def _width_descending(problem: Problem):
    """按宽度降序"""
    return [
        key for key, _ in sorted(
            problem.shapes.items(),
            key=lambda item: item[1][0].calculate_offset_width(),
            reverse=True)
    ]


def _height_descending(problem: Problem):
    """按高度降序"""
    return [
        key for key, _ in sorted(
            problem.shapes.items(),
            key=lambda item: item[1][0].max_y - item[1][0].min_y,
            reverse=True)
    ]


def _aspect_ratio_descending(problem: Problem):
    """按长宽比降序（细长优先）"""
    return [
        key for key, _ in sorted(
            problem.shapes.items(),
            key=lambda item: item[1][0].calculate_offset_width() /
                max(0.001, item[1][0].max_y - item[1][0].min_y),
            reverse=True)
    ]


def _compactness_descending(problem: Problem):
    """按紧凑度降序（面积/外接矩形面积）"""
    return [
        key for key, _ in sorted(
            problem.shapes.items(),
            key=lambda item: item[1][0].area /
                max(0.001, item[1][0].calculate_rectangular_area()),
            reverse=True)
    ]


def insert_shape(sequence, i, j):
    """将位置 i 的零件插入到位置 j"""
    seq = list(copy(sequence))
    item = seq.pop(i)
    if j > i:
        j -= 1
    seq.insert(j, item)
    return seq


def reverse_segment(sequence, i, j):
    """反转序列中 [i, j) 的片段"""
    seq = list(copy(sequence))
    seq[i:j] = seq[i:j][::-1]
    return seq


def or_opt(sequence, i, j, k):
    """OR-opt: 取出 [i, i+k) 的片段，插入到位置 j"""
    seq = list(copy(sequence))
    segment = seq[i:i+k]
    remaining = seq[:i] + seq[i+k:]
    remaining.insert(j, segment)
    # Flatten
    result = []
    for item in remaining:
        if isinstance(item, list):
            result.extend(item)
        else:
            result.append(item)
    return result


class TabuSearch(BaseAlg):
    def __init__(self, problem: Problem, config):
        self.problem = problem
        self.config = config
        self.best_solution: Union[Solution, None] = None
        self.current_solution: Union[Solution, None] = None
        self.tabu_list = deque(maxlen=10)
        self.nfps = dict()
        return

    def solve(self):
        """Multi-restart Tabu Search: multiple independent restarts from
        best_solution, each with fresh tabu list and different random seed."""
        import random as _random
        _random.seed(42)
        logger = logging.getLogger(__name__)

        # --- Construction phase ---
        sorting_strategies = [
            rectangular_area_descending,
            polygon_area_descending,
            offset_polygon_area_descending,
            rectangular_diagonal_descending,
            rectangular_residual_area_descending,
            _width_descending,
            _height_descending,
            _compactness_descending,
        ]

        best_init_obj = float('inf')
        best_init_seq = None
        for strategy in sorting_strategies:
            seq = strategy(self.problem)
            sol = Solution(seq)
            sol.generate_positions(self.problem, self.nfps, self.config)
            sol.generate_objective(self.problem)
            if sol.objective < best_init_obj:
                best_init_obj = sol.objective
                best_init_seq = seq

        # Also try 3 random shuffles
        for seed in [123, 456, 789]:
            _random.seed(seed)
            seq = _random_shuffle(self.problem)
            sol = Solution(seq)
            sol.generate_positions(self.problem, self.nfps, self.config)
            sol.generate_objective(self.problem)
            if sol.objective < best_init_obj:
                best_init_obj = sol.objective
                best_init_seq = seq

        _random.seed(42)  # reset

        self.current_solution = Solution(best_init_seq)
        self.current_solution.generate_positions(self.problem, self.nfps,
                                                 self.config)
        self.current_solution.generate_objective(self.problem)
        self.best_solution = Solution(
            copy(best_init_seq),
            deepcopy(self.current_solution.positions),
            copy(self.current_solution.objective))
        if not self.config['is_production']:
            logger.info('Initial solution objective: {}'.format(
                self.current_solution.objective))

        # --- Improvement phase ---
        max_iter = self.config['local_search_iteration']
        if max_iter <= 0:
            return

        n = len(self.problem.shapes)
        num_restarts = max(1, max_iter // 50)  # e.g., 100 iter -> 2 restarts of 50
        iters_per_restart = max(20, max_iter // num_restarts)

        total_iter = 0
        for restart_idx in range(num_restarts):
            # Fresh start from best_solution with perturbation
            if restart_idx > 0:
                # Perturb: shuffle a segment of the best solution
                seq = list(self.best_solution.sequences)
                k = min(n // 4, random.randint(5, max(5, n // 3)))
                positions = list(range(n))
                random.shuffle(positions)
                # Apply k random swaps as perturbation
                for swap_i in range(k):
                    a = positions[swap_i * 2 % n]
                    b = positions[(swap_i * 2 + 1) % n]
                    seq[a], seq[b] = seq[b], seq[a]

                self.current_solution = Solution(seq)
                self.current_solution.generate_positions(
                    self.problem, self.nfps, self.config)
                self.current_solution.generate_objective(self.problem)
                if not self.config['is_production']:
                    logger.info('Restart {}. perturbed obj={}'.format(
                        restart_idx, self.current_solution.objective))

            # Fresh tabu list for each restart
            tabu_tenure = max(10, n // 10)
            self.tabu_list = deque(maxlen=tabu_tenure)
            no_improve_count = 0

            for local_idx in range(iters_per_restart):
                total_iter += 1

                # Sample candidate swaps and evaluate
                num_candidates = min(5, max(1, n // 10))
                best_swap = None
                best_swap_obj = float('inf')

                for _ in range(num_candidates):
                    i = randint(0, n - 1)
                    j = randint(0, n - 1)
                    if i == j:
                        continue
                    swap_key = (min(i, j), max(i, j))
                    if swap_key in self.tabu_list:
                        continue

                    trial_seq = swap_two_shapes(
                        self.current_solution.sequences, i, j)
                    trial_sol = Solution(trial_seq)
                    trial_sol.generate_positions(
                        self.problem, self.nfps, self.config)
                    trial_sol.generate_objective(self.problem)

                    if trial_sol.objective < best_swap_obj:
                        best_swap_obj = trial_sol.objective
                        best_swap = (i, j, trial_seq, trial_sol)

                if best_swap is not None:
                    i, j, trial_seq, trial_sol = best_swap
                    self.tabu_list.append((min(i, j), max(i, j)))

                    if trial_sol.objective < self.current_solution.objective or \
                       trial_sol.objective < self.best_solution.objective:
                        self.current_solution = trial_sol
                        no_improve_count = 0

                        if trial_sol.objective < self.best_solution.objective:
                            self.best_solution = Solution(
                                copy(trial_seq),
                                deepcopy(trial_sol.positions),
                                copy(trial_sol.objective))
                            if not self.config['is_production']:
                                logger.info('Restart {} Iter {}. NEW BEST: {}'.format(
                                    restart_idx, local_idx, trial_sol.objective))
                    else:
                        no_improve_count += 1

                if not self.config['is_production'] and local_idx % 10 == 0:
                    logger.info('Restart {} Iter {}. current={} best={}'.format(
                        restart_idx, local_idx, self.current_solution.objective,
                        self.best_solution.objective))

            if not self.config['is_production']:
                logger.info('Restart {} done. best={}'.format(
                    restart_idx, self.best_solution.objective))

        return

    def get_best_solution(self):
        return self.best_solution

    def get_current_solution(self):
        return self.current_solution

    def get_best_objective(self):
        return self.best_solution.objective

    def get_current_objective(self):
        return self.current_solution.objective

    def initialize_nfps(self, input_folder, config, batch_id, similar_shapes):
        logger = logging.getLogger(__name__)

        nfps_file_name = _get_json_file_name(config, batch_id)
        nfps_full_name = os.path.join(os.getcwd(), config['output_folder'],
                                      input_folder, nfps_file_name)
        if os.path.isfile(nfps_full_name):
            if not config['is_production']:
                logger.info('NFPs json file exists.')
            with open(nfps_full_name, 'r') as json_file:
                self.nfps = ujson.load(json_file)
        else:
            if not config['is_production']:
                logger.info(
                    'NFPs json file does not exist. Start to calculate NFPs.')
            for index, (hole, shape) in enumerate(
                    product(self.problem.material.holes, similar_shapes)):
                self._calculate_one_nfp(index, hole, shape)
            start_index = len(similar_shapes) * len(
                self.problem.material.holes)
            for index, (shape1, shape2) in enumerate(
                    combinations_with_replacement(similar_shapes, 2)):
                self._calculate_one_nfp(start_index + index, shape1, shape2)
            with open(nfps_full_name, 'w') as json_file:
                ujson.dump(self.nfps, json_file)
                logger.info('NFPs saved to file: {}'.format(nfps_full_name))
        return

    def initialize_nfps_pool(self,
                             input_folder,
                             config,
                             batch_id,
                             similar_shapes,
                             number_processes: int = os.cpu_count() - 1):
        # 最好不要超过cpu数
        logger = logging.getLogger(__name__)

        # self.test_rotation_nfp(similar_shapes, config['clipper'])

        nfps_file_name = _get_json_file_name(config, batch_id)
        nfps_full_name = os.path.join(os.getcwd(), config['output_folder'],
                                      input_folder, nfps_file_name)
        if os.path.isfile(nfps_full_name):
            if not config['is_production']:
                logger.info('NFPs json file exists.')
            with open(nfps_full_name, 'r') as json_file:
                self.nfps = ujson.load(json_file)
        else:
            if not config['is_production']:
                logger.info(
                    'NFPs json file does not exist. Start to calculate NFPs.')
            p = Pool(processes=number_processes)
            logger.info('Prepare the input.')

            rotate_shapes = [
                self.problem.shapes[shape.shape_id][180]
                for shape in similar_shapes
            ]

            # TODO 考虑旋转的情况
            iterator = list()
            iterator.extend(
                product(similar_shapes, self.problem.material.holes))
            # 考虑旋转
            iterator.extend(product(rotate_shapes,
                                    self.problem.material.holes))

            iterator.extend(combinations_with_replacement(similar_shapes, 2))
            iterator.extend(product(similar_shapes, rotate_shapes))

            input_list = [{
                'polygon1': shape1.offset_polygon,
                'polygon2': shape2.offset_polygon,
                'shape1_str': shape1.shape_id,
                'shape2_str': shape2.shape_id,
                'shape1_rotation': shape1.rotate_degree,
                'shape2_rotation': shape2.rotate_degree,
                'precision': config['clipper']['precision']
            } for shape1, shape2 in iterator]
            logger.info('Start to map: generate_nfp_pool.')
            result = p.map(generate_nfp_pool, input_list)
            logger.info('Multiprocessing finished.')
            for single_nfp, shape1_id, shape2_id, shape1_rotation, shape2_rotation in result:
                rotate_nfp = rotate_180_3d(single_nfp)
                self.nfps['{}_{}{}_{}'.format(shape1_id, shape1_rotation,
                                              shape2_id,
                                              shape2_rotation)] = single_nfp
                self.nfps['{}_{}{}_{}'.format(shape2_id, shape2_rotation,
                                              shape1_id,
                                              shape1_rotation)] = rotate_nfp

                shift_x = -self.problem.shapes[shape1_id][0].max_x
                shift_y = -self.problem.shapes[shape1_id][0].max_y
                if shape2_id in self.problem.shapes:
                    shift_x += self.problem.shapes[shape2_id][0].max_x
                    shift_y += self.problem.shapes[shape2_id][0].max_y
                    self.nfps['{}_{}{}_{}'.format(
                        shape1_id, change_degree(shape1_rotation), shape2_id,
                        change_degree(shape2_rotation))] = rotate_180_shift_3d(
                            single_nfp, shift_x, shift_y)
                    self.nfps['{}_{}{}_{}'.format(
                        shape2_id, change_degree(shape2_rotation), shape1_id,
                        change_degree(shape1_rotation))] = rotate_180_shift_3d(
                            rotate_nfp, -shift_x, -shift_y)
            p.close()
            p.join()
            p.terminate()
            logger.info('NFP results gathered.')

            if not config['is_production']:
                with open(nfps_full_name, 'w') as json_file:
                    ujson.dump(self.nfps, json_file)
                    logger.info(
                        'NFPs saved to file: {}'.format(nfps_full_name))
        return

    def _calculate_one_nfp(self, index, shape1, shape2):
        logger = logging.getLogger(__name__)
        if index % 100 == 0:
            logger.info('{} nfps calculated.'.format(index))
        single_nfp = generate_nfp(shape1.offset_polygon, shape2.offset_polygon,
                                  self.config['clipper'])
        # p1相对于p2的nfp取负即为p2相对于p1的nfp
        self.nfps[str(shape1) + str(shape2)] = single_nfp
        self.nfps[str(shape2) + str(shape1)] = rotate_180_3d(single_nfp)


def _get_json_file_name(config, batch_id):
    return '{}_{}_{}_{}_{}_{}_{}_{}_{}_{}'.format(
        batch_id, config['scale'], config['extra_offset'],
        config['extra_hole_offset'], config['polygon_vertices'],
        config['hausdorff_threshold'], config['clipper']['meter_limit'],
        config['clipper']['arc_tolerance'], config['clipper']['precision'],
        config['nfps_json'])
