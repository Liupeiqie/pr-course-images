# 课程 AI 配图与 Premiere 铺图

用于 Codex 的 `pr-course-images` 技能：根据已剪辑课程的实际字幕挑选语义重点，先生成样图，再按授权生成配图并通过 Premiere API／本机桥接放入原序列。

这是技能规则、辅助脚本和测试的发布包。Premiere 本机桥接需另行安装与配置；本仓库不包含桥接、私人课程素材、项目进度或凭据。

## 安装

在已安装 Codex 且带有内置 `skill-installer` 的 Windows 环境中，使用 PowerShell：

```powershell
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-installer\scripts\install-skill-from-github.py" --repo Liupeiqie/pr-course-images --path skills/pr-course-images
```

如果使用自定义 `CODEX_HOME`，使用以下命令定位安装器并明确安装目录：

```powershell
$codexSkillsHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
python -X utf8 (Join-Path $codexSkillsHome 'skills\.system\skill-installer\scripts\install-skill-from-github.py') --repo Liupeiqie/pr-course-images --path skills/pr-course-images --dest (Join-Path $codexSkillsHome 'skills')
```

也可以在 Codex 中说：

> 请使用 skill-installer 从 GitHub 仓库 Liupeiqie/pr-course-images 安装 skills/pr-course-images 技能。

安装后可在下一轮对话调用 `$pr-course-images`；若当前客户端尚未刷新技能列表，重新打开 Codex 后再使用。安装器会拒绝覆盖已存在的同名目录。更新时先将旧技能完整备份到 `skills` 目录以外，再移走原目录并重新安装；项目素材和进度不应放在技能安装目录中。

## 使用条件

- Codex 支持技能及内置图片生成工具，并可读取实际课程字幕和项目文件。
- 运行辅助脚本需要 Python 3.10 或更高版本；脚本仅使用 Python 标准库。
- Premiere 已打开目标工程，API／本机桥接可用。技能优先发现 `premiere` MCP；文档中的 `CodexPremiereBridge` 命令仅适用于已经独立部署该桥接的机器，并非本仓库自带的服务。
- 修改前须成功读取实时工程、序列、轨道与时间信息；状态心跳不能替代实际 ping／工程回读。仅通过 API 操作，不使用界面点击、模拟键鼠或 computer use。

## 能做什么

- 按字幕语义选图，相近内容合并，保留讲者画面间隙；默认含样图最多 15 张，可按当前课程明确要求调整。
- 新课先展示一张实际样图、对应语义与时间，确认风格后继续；已有明确批准的风格可沿用。
- 默认在原序列 V3 铺图，新增图片默认等比 100%→110% 缓推，底部 20% 为字幕安全区；可按用户要求覆盖参数。
- 依据实际字幕文本和轨道辨别 C1／C2，按已剪辑序列的字幕边界定位。原始 SRT 仅作核对映射，普通 timeline 接口不包含原生字幕轨。
- 按授权补图、改稿与原位替换、剪辑后重对齐和断点续跑。保留旧素材、原音视频、字幕及序列长度，写入后实际回读。
- JSON 记录精确进度和未决请求，MD 保留当前有效素材、实际时码、授权、证据及限制；恢复时先核对最新证据和实际工程。

默认素材根目录为 `~/Pictures/pr-course-images`，课程分别放在其下。可在任务中指定其他根目录；辅助 CLI 的 `init` 命令支持 `--root`。这里的 `~` 表示当前用户主目录，不依赖作者的盘符或目录结构。

## 使用示例

先生成样图：

> 用 $pr-course-images 给当前 PR 序列按实际字幕选关键点，先只生成一张样图，展示对应语义和时间给我确认。

确认后铺图：

> 样图风格确认，继续生成本课已规划配图并放入原序列 V3，按实际 C1/C2 字幕安排起止，100% 到 110% 缓推，完成后回读验证。

指定素材位置：

> 本课素材根目录用 D:/CourseImages，课程名为“示例课程”。继续上次未完成步骤，先核对归档和实际工程，不重复生成已有合格图片。

更多提示词见 [触发提示词](skills/pr-course-images/references/触发提示词.md)，完整执行规则见 [SKILL.md](skills/pr-course-images/SKILL.md)。

## 真实能力边界

`scripts/workflow.py` 是离线状态管理与 Premiere 脚本载荷辅助程序，不会自行连接 Premiere 或调用图片模型。技能中的完整流程需要 Codex 调用实际图片工具和可用桥接，并按项目验证；安装本包不等于具备全部自动化能力。

历史 CLI 仍有独立限制：空顶轨布局、部分固定间隔校验、按专轨前缀递增写入，以及旧保存脚本仅接受返回值 0。它尚未实现非空 V3 复用、上层图形字幕共存、跨课程直接沿用风格、单图替换、缓推关键帧和剪辑后重对齐。相关分支需要另行发现并验证可用的项目脚本或桥接调用；能力不足时明确报告未执行范围。不能用伪造证据、清空已有轨道或重复写入来绕过限制。

未知或超时写入须先查询请求结果并回读工程，不能直接重放。导出帧可能不含原生字幕；JSON／磁盘核验也不等于完整画面与听音验收。历史 `archive` 命令会从旧清单重建归档，使用前必须确认清单包含最新有效证据，避免覆盖更新的 MD 快照。详见 [命令参考与能力边界](skills/pr-course-images/references/execution.md)。

## 仓库内容与验证

```text
skills/pr-course-images/
  SKILL.md
  agents/openai.yaml
  references/
  scripts/workflow.py
  scripts/premiere.jsx
  tests/test_workflow.py
```

在仓库根目录运行现有离线测试：

```powershell
python -X utf8 -B -m unittest discover -s skills/pr-course-images/tests -v
```

这些测试验证离线状态管理和载荷，不证明任意 Premiere 版本的实时写入、生图或视听验收通过。
