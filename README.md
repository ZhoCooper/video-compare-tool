# 视频合成工具

自用的一个 Windows 桌面小工具：把图片序列或视频套上原片，做出成片、上下对比片、叠片；也能把多段素材按顺序拼成一条长片，或把偏暗的视频批量提亮到能看清。界面用 tkinter，引擎是内置的 ffmpeg / ffprobe，打包成单文件 exe 后无需安装 Python。

详细用法见 [使用说明.md](使用说明.md)。

## 下载现成 exe

不想装 Python、不想自己打包的话，直接去 [Releases](../../releases) 下最新一版的 exe（约 67 MB，ffmpeg / ffprobe 已内置），双击就能用。

资产文件名是 `video-compare-tool-v1.0.0.exe` 这种英文名——GitHub 的 Release 不接受中文资产名（传上去会被静默改成 `default.exe`），所以二进制用英文名、下到本地想叫什么都行。

exe 体积大，所以二进制不进仓库、只挂在 Release 上；源码与文档始终在 main 分支。

## 三个标签页

**上下对比 / 叠片**

- 上轨选原片，下轨选素材（视频文件或图片帧序列二选一）。
- 输出三选：图片合成成片、上下对比视频（vstack）、叠片（各 50% 混合）。
- 帧率默认跟随原片（用 24000/1001 这类分数串，不写 23.976），成片分辨率默认也跟着原片走。

**顺序拼接**

- 添加多个视频 / 图片序列 / 整个文件夹，列表从上到下就是成片的播放顺序，行可以直接拖拽改顺序。
- 每段可单独掐头去尾（入点 / 出点，解码后按帧精确裁剪）。
- 参数完全一致时走 `-c copy` 无损直拼；不一致就先统一规格（同宽高 / 同帧率 / 同像素格式 / 同音频）再合并。

**视频提亮**

- 把偏暗的视频批量提亮到能看清，保持原片分辨率、帧率与音频，只调画面明暗。
- 三档预设：轻度 / 标准 / 强力；默认先降噪（提亮会把暗场噪点一起放大），再用 curves 抬暗部黑场、eq 调对比 / 伽马 / 亮度。
- 逐段转码输出 `原名_提亮.mp4`，帧率按各片自身的分数帧率卡死整帧长度。

## 编码器

参数区可选「自动（有显卡用显卡）」「CPU（兼容最好）」「显卡（NVENC）」，两页共用，选择会被记住。

- 自动：启动时真编一帧探测 NVENC，能用就上显卡，不能用就回退 CPU 并在日志写明原因。
- 显卡走 NVENC 恒定 QP（`-rc constqp -qp CRF-1`），与 x264 的 CRF 同档位；实测同画质快 4~9 倍，体积约 +12%。
- 滤镜（缩放 / 补边 / vstack / 叠片）仍走 CPU：ffmpeg 没有对应的 GPU 实现，硬走显存来回拷贝更慢。

## 配置记忆

编码器选择、各级目录、提亮档位与降噪开关写在 `%LOCALAPPDATA%\视频合成工具\config.json`，下次启动自动沿用；路径失效则跳过。删掉该文件即恢复默认。

## 运行与打包

**直接运行源码**：需要本机 Python 3.12（自带 tkinter）以及外部 ffmpeg / ffprobe。

```powershell
python video_compare_tool.py
```

**打包单文件 exe**（把 `<ffmpeg目录>` 换成本机 ffmpeg 所在目录）：

```powershell
python -m PyInstaller --onefile --windowed --noconfirm --name "视频合成工具" `
  --add-binary "<ffmpeg目录>\ffmpeg.exe;." `
  --add-binary "<ffmpeg目录>\ffprobe.exe;." video_compare_tool.py
```

产物在 `dist\视频合成工具.exe`，复制到根目录即生效。exe 与 ffmpeg 二进制不进本仓库。

## 已知取舍

- 拼接时每段用 `-frames:v N`（N = 时长 × 帧率）卡死整帧长度，不用纯 `-t` 秒数：后者会在段尾留半帧，容器被读成 48fps 假帧率，导入剪辑软件会出现重复帧。
- 补静音段不用 `-shortest`（在 filter_complex 下会失控，一直编码下去），改为 `-t` 与 `-frames:v` 双卡。
- 所有子线程到界面的动作都走队列回主线程，避免 `main thread is not in main loop`。
