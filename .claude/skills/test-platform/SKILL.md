---
name: test-platform
description: 测试平台 profile 的检查与生成入口。校验 profile 逐字段结论、合并预览来源层、连板探测 mask 可用位、从用例库生成判据草稿。当用户要"校验 profile""看这个配置能不能用""探测板子 mask""生成判据配置"时使用。
---

# test-platform

给测试平台（`test_runner_web/backend`）的 profile 提供命令行入口。

**这不是全自动生成器**：骨架、判据类型这类确定性内容可以生成，
`usable_mask_positions` / `mask_positions` 是上板实测的物理事实，
只能靠 `probe` 探测，或人工填。占位符固定是 `<★需实测>`。

所有业务逻辑都在 `backend/app/core/` 下，脚本只是参数封装。
脚本位置：`backend/scripts/test_platform_cli.py`，用 backend 的 venv 跑：

```bash
cd backend && ./venv/bin/python scripts/test_platform_cli.py <子命令> ...
```

任何子命令都可加 `--json` 拿到原始结构。

## check — 校验一份 profile

```bash
./venv/bin/python scripts/test_platform_cli.py check --profile projects/chery.yaml
```

逐字段输出：错误（阻断）/ 警告 / 提示，以及仍是 `<★需实测>` 的字段路径。
有 error 时退出码 1，无问题为 0，文件不存在为 2。

profile 路径相对于 `backend/runtime/profiles/`：`defaults.yaml`、
`projects/<name>.yaml`、`boards/<name>.yaml`。

## diff — 合并预览与来源层

```bash
./venv/bin/python scripts/test_platform_cli.py diff --profile projects/chery.yaml
```

按 `defaults → boards/<board> → projects/<project>` 深合并，列出每个叶子键
现在的值和它来自哪一层。排查"为什么这个阈值是 0.8"时先跑这个，
不要去猜哪份文件覆盖了它。非法层不阻断整条链，会列在 skipped 里。

## probe — 连板逐位探测 mask

```bash
./venv/bin/python scripts/test_platform_cli.py probe \
  --stream-cmd 'cd ~/cbn && ./cam_test -m 0x0010 -f 30' \
  --host user@10.10.134.116 --password xxx --name mysoc --save
```

逐位点亮 mask 组后重跑起流，看哪一位能真正出流。**必须逐位**：组合失败
没法归因到具体某一位。单次命令超时默认 60s。

结果里的 `usable_mask_positions` 才填进 profile，失败位保留原因。
`--save` 会写入 `runtime/profiles/_drafts/boards/`，同名自动加 `-2`/`-3`，
**永不覆盖正式 profile**；`_drafts` 不会被 `list_profiles` 枚举。

没有板子在线时不要跑这个命令，也不要编造探测结果。

## gen-criteria — 从用例库生成判据草稿

```bash
./venv/bin/python scripts/test_platform_cli.py gen-criteria \
  --cases docs/cases/xxx.xlsx --name chery-criteria --save
```

统计用例 `expected_result` 里实际出现的判据类型，生成 `criterion_mapping`
草稿；阈值沿用 defaults 并标 `needs_review`。覆盖的 7 种类型：
`log_keyword_present` / `log_keyword_absent` / `return_code_zero` /
`file_exists_yuv` / `long_run_no_error` / `loop_no_error` / `numeric_fps`。

样本少于 3 条时结论不可靠，要如实告诉用户。

## 常用组合

- 改完一个项目 profile 后：`check` → 有 error 就修 → `diff` 确认覆盖层符合预期
- 新板卡入网：`probe --save` → 把草稿里的 `usable_mask_positions`
  合进正式 `boards/<name>.yaml` → `check` 一遍
- 用例库加了一批 FPS 判据：`gen-criteria` 看新增了哪几类，再人工核阈值

## 边界

- 不擅自改正式 profile；草稿要用户确认后才合入
- `probe` 要连真实板子，凭据从用户那里要，不要写进仓库
- 顺手看到的既有失败（比如 `test_class_uml_emit`）不要修，除非用户点名
