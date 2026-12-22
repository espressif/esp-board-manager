# ESP Board Manager ecosystem / 生态统计

Updated at / 更新时间: **2026-12-22T04:19:51Z**

| Metric / 指标 | Count / 数量 |
| --- | ---: |
| Supported boards / 适配的板卡 | 218 |
| Projects using Board Manager / 支持的项目 | 115 |

The scanner compares board definitions across all public sources. It adds new models automatically, counts matching sources once and leaves ambiguous matches for review. The count measures published board definitions, independent of hardware testing.

扫描脚本将所有公开来源的板卡定义与已有型号清单比对。新型号自动计入，同款板卡的多个来源只计一次，存在歧义的定义待核实后再计入。统计依据为公开的板卡定义。

Projects using Board Manager are counted once per public, non-fork, non-template repository when its default-branch component manifest or dependency lock records an ESP Board Manager dependency, including resolved dependencies and verified dependencies through one published Registry component. Configured cache and embedded upstream paths are excluded.

支持的项目按公开、非 fork、非模板仓库去重，依据默认分支组件清单或依赖锁文件中的 ESP Board Manager 依赖记录统计，包含已解析的依赖和经注册表发布版本核实的一层间接依赖。配置指定的缓存和内嵌上游路径不计入。
