# 命令参考与能力边界

当前流程以SKILL.md为准。本文件保留历史CLI用法，不能把脚本限制当作用户必须重新批准的政策。该CLI尚未实现非空V3复用、图形字幕上层共存、直接沿用跨课风格、单图替换、缓推关键帧和剪辑后重对齐；这些分支需按需检查并复用课程已有脚本或经验证的PR桥接调用。不得伪造CLI证据绕过校验，也不能假称只更新本文就修复了脚本。

脚本为 Python 标准库；不会自己连接 PR 或调用图片模型。主控将它输出的 JSON 传给实际工具。相对脚本路径以下用 `W` 代指完整 `scripts/workflow.py`，`M` 代指课程目录 `配图清单.json`。JSON 输入文件 UTF-8，快照只保存桥接返回的 `result.data`，不是 MCP content 包装。

## 只读 preflight 与轨道绑定

1. `python W snapshot-script --output snapshot-call.json` 得到 `{script:...}`。补 `expected_project_path`、`expected_sequence_id` 后调用 `premiere_execute`；这段只读，不存盘、不动播放头、不访问字幕。先前应已 `ping/project/timeline` 真正成功。返回字段包括 project_path、sequence_id、timebase_ticks、zero_point_ticks、end_ticks、width、height、tracks、capabilities。保存为 `before-track.json`。
2. `python W init --course "课程名" --srt "序列字幕.srt" --snapshot before-track.json`。其他项目或用户指定目录用 `--root`。输出清单路径与 baseline hash。超15时 `--max-images N --quote "用户明确超限指示"`。已有课程不重新init覆盖进度。
3. 仅当实际采用新顶层空轨方案：用户在选定原序列新增顶层空视频轨，按清单 `track_name` 命名，快照保存 `after-track.json`，再 `python W bind-track --manifest M --snapshot after-track.json`。原有空轨重命名会被该命令拒绝；此命令只支持多出这一条新轨，不代表通用流程需要新增顶轨。当前工作流默认使用V3，新增轨API能力需单独验证。

用户已明确选择已有空轨且满足此CLI限制时：`python W bind-existing --manifest M --snapshot current.json --track-index 2 --quote "实际授权原话"`（索引从0起，2即V3）。该命令只记录绑定，不写PR、不改轨名。其实现要求快照与init基线一致、目标为空/未锁定/未静音/身份唯一且其上普通视频轨全空；后续也检查上层空轨。已绑定非空V3或上层角标/字幕图形场景不适用，不能为过校验清轨或重复索授权。命令保存目标ID、索引、名称、授权和时间，仅从保护基线排除目标轨；输出新的 `snapshot_sha256`，此CLI字幕证据使用绑定后的基线hash。

## 字幕证据与计划

`python W captions --manifest M --input captions.json`，证据由实际字幕/时间线核对产生，不能凭空填 true：

```json
{"kind":"sequence_export","caption_layer":"native_captions","srt_sha256":"<实际字幕hash>","snapshot_sha256":"<绑定后status返回baseline hash>","independent_captions_visible":true,"cut_boundaries_checked":true,"method":"记录序列导出来源及逐个剪切点核对方法","reviewer":"实际核对者","anchors":[{"position":"start","sequence_time":"...","text":"..."},{"position":"middle","sequence_time":"...","text":"..."},{"position":"end","sequence_time":"...","text":"..."}]}
```

字幕毫秒时间从序列零时刻开始，不是显示时码；有非零 sequence zero point 时先归一。`aligned_to_edited_sequence` 要有实际对齐证据；此CLI不实现原始source SRT跨剪切映射。它的captions门槛仅支持已验证独立原生字幕及空顶轨布局；不支持证据未齐或图形字幕上层共存时，使用当前流程的分项记录，不伪填true。实际C1/C2依据文本和轨道辨别。普通timeline不含原生字幕；合成导出帧也可能不含原生字幕，分别记录字幕边界数据与字幕画面验证状态。

`python W plan --manifest M --input plan.json`：

```json
[{"topic":"布施的譬喻","start_ms":12000,"end_ms":22000,"topic_end_ms":24500,"cue_ids":[3,4],"reason":"具体故事开始，后续切回抽象解释时退出；与上一图不同","prompt":"简洁庄重的叙事插画，具体描述与字幕相符的场景，无文字，16:9，底部20%简洁"}]
```

cue_ids为解析字幕的1起始顺序。序列相对毫秒经整数换算：开始向上、结束向下对齐帧。此CLI拒绝重叠、零时长、超过序列和相同主题名。它的间隔默认1000ms，init可用 `--min-gap-ms N`，低于1000会强制要求 `--gap-override-quote`。这只是旧实现限制，不是当前流程审批门槛；不要编造用户原话，应选适配当前已授权计划的执行方式。密集程度仍由独立语义重点和讲者自然间隔决定。文件名采用开始时刻毫秒，不是drop-frame显示码。

## 图片阶段

- 每次先取得当前快照，`python W next-image --manifest M --snapshot current.json --output one-image.json`。在调用内置 image_gen 前就写 pending，保证中断可恢复。该输出只含一张图的上下文。
- 使用内置 image_gen；不使用CLI/API key fallback。确认文件实际落点，打开检查内容/无文字/字幕安全区。登记：`python W register --manifest M --source "工具实际png路径" --input inspection.json`。inspection 为 `{"visually_checked":true,"no_text":true,"caption_safe":true,"notes":"实际检查结果"}`。要求 PNG 和精确长宽比；不要只改后缀。比例不符时用内置图片工具修正或重生成，先记录实际情况，不伪造尺寸。
- 新课展示第一张实际图片、语义、时间及保存路径，确认后 `python W confirm-style --manifest M --quote "用户原话"`。主控不能替用户填确认。此CLI强制先登记首图再confirm-style；用户已明确沿用风格时不要再次问确认，记录已有授权并采用适配的执行方式。
- 已知终态图片失败且无文件时 `python W fail-image --manifest M --input failure.json`，证据为 `{"terminal":true,"generated_file_exists":false,"tool_result_id":"实际失败结果ID","reason":"实际原因"}`。记录失败后同图片可再次 next-image，最多两次失败尝试后停止查因，不能自动无限重试。工具结果不明时不填 terminal，保持 pending 查结果；若已有实际文件则 register 恢复。
- 样图风格拒绝时 `interrupt` 留档并保留文件与原清单版本；只重生成修正项。用户要求预览则等待确认，直接要求改成/替换则按授权执行，不额外索确认。当前CLI不自动删除/重置样图，也不支持原位替换。

## PR 写入与恢复

1. 写入已授权时先保存当前内存状态并核验，再备份。历史命令 `python W prepare-save --manifest M --snapshot current.json --output save-call.json` 生成的JS强制 `app.project.save()` 返回0，**尚未修复**；本机成功也可能返回true。不要直接执行不适配的保存脚本，改用已验证调用并核对回执/实时及磁盘结果。已执行而回报异常时先查请求和实际保存状态，不能把true误判为未保存并重放。此CLI的 `record-save --manifest M --input save-result.json` 接受实际 `{saved:true,snapshot:...}` 证据；再取快照并 `backup --manifest M --snapshot current.json`。仅技能/文档/只读诊断请求不保存。未知保存保持未决，不能假定备份包含内存内容。
2. 新快照 → `python W prepare-write --manifest M --snapshot current.json --output write-call.json`。返回正好一个 `premiere_execute` 参数对象。先保存这个文件，再调用工具；写入范围已是具体可审核的单张目标。工具不会替代授权判断。
3. 将返回请求 ID 即刻存入：`python W request --manifest M --request-id ID`。成功/已查询到最终 completed/failed 后才加 `--resolved`；unknown/running 不能 resolved。即使 execute 报错也可能部分成功，先 readback，不重放。
4. 再运行只读 snapshot 并保存，`python W readback --manifest M --snapshot actual.json`。它核对所有原轨/原片段未变化以及专轨精确图片前缀。即使清单尚未记 placed，实际已存在的正确片段也会识别跳过。请求已终结但图片不存在时清 pending，允许重新 prepare；不终结则不能清除。
5. 每张循环并回读。以API导出实际缓推末帧检查构图、腿脚/持物及字幕安全区；原音视频/序列时长用保护摘要比较，听音与字幕画面单独记录。`python W finish --manifest M --input review.json` 是旧版完整视听门槛，要求 `image_ids` 全部ID、`original_audio_intact`、`independent_captions_visible`、`fullscreen_images`、`gaps_and_topic_ends` 都为true及notes，仅有真实证据才能用；不应因尚未听音而阻塞其他已授权操作或虚填通过。分项交付可记录“铺图及数据验证完成，字幕画面/听音未验收”。最后用已验证的保存调用保存并核验；最终保存不覆盖原始备份。

保存已确认终态失败时（不是unknown/running），先request记录其最终状态并实时回读，`python W fail-save --manifest M --snapshot actual.json --input save-failure.json`；证据为 `{"terminal":true,"saved":false,"request_id":"与pending匹配的实际ID","reason":"实际失败原因及修复情况"}`。它仅在请求已终结、快照仍匹配时释放pending，记录失败并使旧保存/备份资格失效，不宣称完成。先排除失败原因再prepare-save重试；未知保存不得清pending或重放。

此CLI写入使用公开DOM的importFiles、ProjectItem.setScaleToFrameSize、Track.overwriteClip、TrackItem.end=Time，只支持专轨递增追加与精确前缀恢复。非前缀片段阻塞是该实现限制，不授权清空已有V3；改用能避开既有片段的已验证写入方式。`Time.ticks`用精确字符串，overwriteClip位置参数按官方示例用Time.seconds，最终start/end ticks须精确回读。此CLI不设置100%→110%动画；动画需另用已验证脚本，末关键帧为源inPoint＋可见时长－1帧。

CLI清单与归档分别以临时文件+os.replace原子替换；`archive`仅在清单已包含最新有效证据时用于重建，不能覆盖更新的当前快照。失败用 `interrupt --reason ...` 留档，未知写入pending保留。`invalidate`锁住该CLI后续生成/写入；它不自动重新映射或撤销PR片段。当前流程仅重审受影响项，保留旧版本。

## 课程风格记录

课程风格和授权保存在使用者各自的课程归档中，本发布包不附带私人课程记录。续跑时读取目标课程当前归档，核对已确认样图、有效图片版本、例外授权和动画参数；不要把另一课程的历史样例升级为未来课程规则。用户明确沿用某课风格时，以该课实际归档与样图为依据。

## 实际能力及来源

开发环境历史探测（不代表安装者环境）：Premiere 26.0.2 / CEP12的 `overwriteClip` 存在，`videoTracks.addTrack`、`addTracks` 均undefined。该次仅只读探测；使用者必须在自己的环境实时验证接口能力，并将实际写入与回读证据保存在课程归档中。不得由方法存在推断写入成功。

- Adobe 官方 [PProPanel JSX](https://github.com/Adobe-CEP/Samples/blob/master/PProPanel/jsx/PPRO/Premiere.jsx)：importFiles、setScaleToFrameSize、track overwriteClip 的 seconds 参数。
- Adobe 官方 [历史类型声明](https://github.com/Adobe-CEP/Samples/blob/master/TypeScript/typings/PremierePro.11.1.2.d.ts)：Time ticks 字符串、track集合；旧声明的只读属性不作为现代写入能力证据。
- Adobe 官方 [API文档](https://github.com/Adobe-CEP/Samples/blob/master/TypeScript/PProPanel-vscode/payloads/api_doc.html)：Project.save 返回0表示成功。
- Adobe 工程师 Bruce Bullis 的 [修改 TrackItem.end 示例](https://community.adobe.com/questions-729/setting-the-in-and-out-points-of-a-clip-using-an-extension-and-other-related-questions-1419096)：以 Time 对象更新片段结尾；不代表本机已通过验收。

脚本不调用 caption 文本、QE、虚构 addTrack 或 UXP API，不新建桥接/插件。实际API行为不符时保留快照、请求ID和部分结果，明确阻塞。
