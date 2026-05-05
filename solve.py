#!/usr/bin/env python3
"""
Autoresearch solve script for irregular-nesting.
Runs all instances and reports utilization + material length + time.
Configurable via command-line overrides or config_local.yaml.
"""
import sys
import os
import json
import logging
from timeit import default_timer as timer
from copy import copy, deepcopy

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.domain import problem
from src.geometry import nfp_generator, similarity
from src.input_handler import data_reader, env
from src.local_search.framework.tabu_search import TabuSearch
from src.local_search.domain.solution import Solution
from src.local_search.evaluation.evaluation import check_feasibility_distance


def solve_one_instance(material_file, shape_file, config, input_dir,
                       output_results=True):
    """Solve a single instance and return metrics."""
    logger = logging.getLogger(__name__)
    start = timer()

    scale = config['scale']
    import math

    # Ensure output dirs exist (submit/DatasetA, figure/DatasetA, etc.)
    for folder_key in ['output_folder', 'figure_folder']:
        out_dir = os.path.join(os.getcwd(), config[folder_key], input_dir)
        os.makedirs(out_dir, exist_ok=True)

    # Construct problem instance
    material = data_reader.read_material_from_csv(material_file, scale)
    offset_spacing = math.ceil(material.spacing / 2) + config['extra_offset']
    hole_offset_spacing = math.ceil(material.spacing / 2) + config['extra_hole_offset']

    for hole in material.holes:
        hole.approximate_regular_polygon(config['polygon_vertices'], hole_offset_spacing)

    if config.get('is_debug', False):
        shape_dict, batch = data_reader.read_shapes_from_csv(
            shape_file, offset_spacing, config, scale,
            config.get('debug_max_piece', 10))
    else:
        shape_dict, batch = data_reader.read_shapes_from_csv(
            shape_file, offset_spacing, config, scale)

    instance = problem.Problem(shape_dict, material, offset_spacing, batch)

    # Get similar shapes for NFP optimization
    similar_shapes = similarity.get_similar_polygons(
        instance, config['hausdorff_threshold'], config.get('is_production', False))

    # Solve
    tabu_search = TabuSearch(instance, config)
    tabu_search.initialize_nfps_pool(input_dir, config, batch, similar_shapes)
    tabu_search.solve()

    # Get result
    solution = tabu_search.get_best_solution()
    objective = tabu_search.get_best_objective()

    # Calculate utilization
    total_area = sum(candidate_shapes[0].area
                     for candidate_shapes in instance.shapes.values())
    utilization = total_area / (objective * material.height) if objective > 0 else 0

    end = timer()
    elapsed = end - start

    result = {
        'batch': batch,
        'utilization': round(utilization * 100, 3),
        'material_length': round(objective / scale, 3),
        'time': round(elapsed, 2)
    }

    if output_results:
        print(f"[{batch}] utilization={result['utilization']:.3f}% "
              f"length={result['material_length']:.3f}m "
              f"time={result['time']:.1f}s")

    return result


def solve_all(config):
    """Solve all instances and return summary."""
    data_dir = os.path.join(os.getcwd(), config['input_folder'])
    results = []

    for root, dirs, files in os.walk(data_dir):
        for input_dir in sorted(dirs):
            instance_dir = os.path.join(root, input_dir)
            for file in sorted(os.listdir(instance_dir)):
                if config['material_str'] in file:
                    material_file = os.path.join(instance_dir, file)
                    shape_file = material_file.replace(
                        config['material_str'], config['shape_str'])
                    if os.path.exists(shape_file):
                        result = solve_one_instance(
                            material_file, shape_file, config, input_dir)
                        results.append(result)

    # Summary
    if results:
        avg_util = sum(r['utilization'] for r in results) / len(results)
        avg_length = sum(r['material_length'] for r in results) / len(results)
        total_time = sum(r['time'] for r in results)

        print(f"\n{'='*60}")
        print(f"SUMMARY: {len(results)} instances")
        print(f"  Avg utilization: {avg_util:.3f}%")
        print(f"  Avg length:      {avg_length:.3f}m")
        print(f"  Total time:      {total_time:.1f}s")
        print(f"{'='*60}")

        return {
            'avg_utilization': round(avg_util, 3),
            'avg_length': round(avg_length, 3),
            'total_time': round(total_time, 1),
            'num_instances': len(results),
            'per_instance': results
        }
    return None


def load_config(overrides=None):
    """Load config with optional overrides."""
    config = env.get_configuration()
    config['is_production'] = False
    if overrides:
        config.update(overrides)
    return config


if __name__ == '__main__':
    # Simple CLI for parameter overrides
    overrides = {}
    for arg in sys.argv[1:]:
        if '=' in arg:
            key, val = arg.split('=', 1)
            try:
                overrides[key] = float(val) if '.' in val else int(val)
            except ValueError:
                overrides[key] = val

    config = load_config(overrides)

    # Setup minimal logging
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')

    result = solve_all(config)

    # Write results to JSON for easy parsing
    if result:
        os.makedirs('experiments', exist_ok=True)
        with open('experiments/batch_results.json', 'w') as f:
            json.dump(result, f, indent=2, default=str)
