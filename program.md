# Irregular Nesting Autoresearch

## 项目概述

面料裁切利用率优化 — 不规则多边形排样问题（Irregular Nesting Problem）。
给定面料（矩形，可能有瑕疵）和多个不规则零件，在面料上排列零件使面料长度最小化（利用率最大化）。

## 算法架构

**核心方法**: Bottom-Left 启发式 + NFP (No-Fit Polygon) + Tabu Search 局部搜索

1. **构造阶段**: 按 序列顺序 逐个放置零件，使用 Bottom-Left 启发式 + IFP/NFP 碰撞检测
2. **改进阶段**: Tabu Search 交换零件顺序（`local_search_iteration` 次），保留更优解

**关键参数**:
- `initial_weight`: BL 启发式 x 轴初始权重 (0.5)
- `increment_weight`: 每步 x 轴权重增量 (0.1)
- `local_search_iteration`: 局部搜索迭代次数 (0, 即关闭)
- `extra_offset`: 额外间距偏移 (3)
- `extra_hole_offset`: 瑕疵额外间距 (0)
- `hausdorff_threshold`: 形状相似性阈值 (0)
- `scale`: 坐标缩放 (10)
- `clipper.precision`: 多边形清理精度 (1.2)
- `clipper.meter_limit`: Clipper 偏移限制 (2)
- `clipper.arc_tolerance`: 圆弧容差 (0.2)
- 排序策略: `rectangular_area_descending` (默认), 其他可选: `polygon_area_descending`, `offset_polygon_area_descending`, `rectangular_diagonal_descending`, `rectangular_residual_area_descending`

## 实验设置

- **实例**: DatasetA (L0002, L0003) + DatasetB (L0004, L0005) = 4 个实例
- **时间预算**: 每实例 ~5 分钟
- **最大实验轮数**: 50
- **评估指标**: 平均利用率 (avg_utilization, higher is better); 布料长度 (material_length, lower is better)

## 可修改范围

**可以修改**:
- `config_local.yaml` 中的所有参数
- `solve.py` 中的算法流程
- `src/local_search/` 下的搜索策略
- `src/local_search/construction/constructor.py` 排序策略
- `src/local_search/evaluation/position.py` 放置启发式

**不可修改**:
- `src/geometry/` 下的 NFP 计算（保证几何正确性）
- `src/domain/` 下的数据结构
- `data/` 下的输入数据
- `src/input_handler/` 下的数据读取
- `src/output_handler/` 下的输出格式

## 输出格式

每次实验输出每个实例的:
- batch_id (如 L0002)
- utilization (利用率 %)
- material_length (面料长度)
- 运行时间 (s)

## 日志

results.tsv: experiment<TAB>avg_util<TAB>avg_length<TAB>status<TAB>description

## 实验循环

1. 修改 solve.py 或 config 参数
2. Git commit
3. 运行 solve.py, 输出到 run.log
4. 提取指标
5. 记录到 results.tsv
6. 如果改进: keep; 如果变差: discard, 恢复
