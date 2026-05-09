# DouyinHarbor

DouyinHarbor 是一个本地运行的抖音用户主页视频导出工具。它会启动项目专用 Chrome，复用浏览器登录态，滚动采集主页作品，自动审核 manifest，并把视频和音频分别导出到固定目录。

本项目不依赖已部署的 `Douyin_TikTok_Download_API` 服务；只参考其 Douyin Web 接口形态和实现思路。

## 目录结构

```text
DouyinHarbor/
├─ douyin_export.py        # 主入口：交互、Chrome、采集、审核、下载、音频提取编排
├─ douyin_web_client.py    # Douyin Web 本地客户端：详情请求、页面数据解析、ID 提取
├─ extract_audio.py        # 音频提取：封装 ffmpeg / imageio-ffmpeg
├─ requirements.txt        # Python 依赖
├─ config.example.json     # 示例配置，可复制为 config.json
├─ selected.example.txt    # 指定视频输入示例，可复制为 selected.txt
├─ README.md               # 使用文档
├─ AGENTS.md               # Agent 协作约定
├─ config.json             # 本地配置，不提交
├─ selected.txt            # 本地指定视频列表，不提交
├─ chrome-profile/         # 项目专用 Chrome profile，不提交
├─ downloads/              # 视频和 manifest 输出，不提交
├─ audio/                  # 音频输出，不提交
├─ .vendor/                # 本地 vendor 依赖，不提交
└─ __pycache__/            # Python 缓存，不提交
```

核心代码只有三个 Python 文件：`douyin_export.py`、`douyin_web_client.py`、`extract_audio.py`。其它可提交文件主要是文档、示例配置和依赖说明。

## 功能

- 支持任意抖音用户主页链接。
- 支持导出主页全部视频。
- 支持只导出指定视频，默认读取项目根目录 `selected.txt`。
- 自动启动项目专用 Chrome profile，首次登录后后续复用登录态。
- 自动滚动主页并采集 `/video/<aweme_id>` 和 `/note/<aweme_id>` 候选链接。
- 自动审核 manifest，过滤重复、非目标作者、非视频、详情不可取、缺少视频地址的作品。
- 视频统一保存到 `downloads/<sec_user_id>/`。
- 音频统一保存到 `audio/<sec_user_id>/`。
- Cookie 只在运行时从 Chrome 读取，不写入配置文件，不打印明文。

## 环境准备

需要本机已安装：

- Python 3.10+
- Google Chrome
- Playwright Python 包

安装 Python 依赖：

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

如果只使用本机已安装 Chrome，通常不需要 Playwright 下载 Chromium，但保留上面的命令可以补齐浏览器驱动环境。

## 快速开始

交互式运行：

```powershell
python .\douyin_export.py
```

程序会提示：

1. 输入抖音用户主页链接。
2. 选择下载范围：全部视频或指定视频。
3. 指定视频模式下输入 `selected.txt` 路径，或直接粘贴视频链接/ID。
4. 选择导出方式：只视频或视频+音频。
5. 确认输出目录和下载数量。

首次运行会打开项目专用 Chrome profile：`chrome-profile/`。请在打开的 Chrome 窗口中登录抖音，登录完成后回到终端按 Enter 继续。

## 命令示例

导出主页全部视频和音频：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope all --export video-audio -y
```

只导出主页全部视频：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope all --export video -y
```

导出指定视频，默认读取项目根目录 `selected.txt`：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope selected --export video-audio -y
```

导出指定文件里的视频：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope selected --selection .\selected.example.txt --export video -y
```

只采集和审核，不下载：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope all --dry-run
```

## 参数说明

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `--config` | `config.json` | 配置文件路径。不存在时使用内置默认值。 |
| `--user-url` | 配置里的 `user_url` | 抖音用户主页链接。 |
| `--chrome-user-data-dir` | `chrome-profile` | 项目专用 Chrome 用户数据目录。 |
| `--download-dir` | `downloads` | 视频输出根目录。 |
| `--audio-dir` | `audio` | 音频输出根目录。 |
| `--scope` | `all` | 下载范围：`all` 全部视频，`selected` 指定视频。 |
| `--selection` | `selected.txt` | 指定视频输入。可以是文件路径，也可以是直接粘贴的视频链接/ID。 |
| `--export` | `video-audio` | 导出方式：`video` 或 `video-audio`。 |
| `--audio-format` | `m4a` | 音频格式：`m4a` 或 `mp3`。 |
| `--max-items` | `0` | 最多下载数量，`0` 表示不限。 |
| `--delay` | `0.3` | 审核/下载之间的间隔秒数。 |
| `--max-rounds` | `180` | 全量模式下最大滚动轮数。 |
| `--stable-rounds` | `12` | 连续多少轮没有新增作品后停止滚动。 |
| `--dry-run` | `false` | 只采集和审核，不下载。 |
| `-y`, `--yes` | `false` | 跳过最终确认，直接执行。 |

## selected.txt 格式

`selected.txt` 每行一个视频链接或 `aweme_id`，允许空行和 `#` 注释：

```text
# 支持完整视频链接
https://www.douyin.com/video/1234567890123456789

# 也支持直接写 aweme_id
1234567890123456789
```

指定视频模式不会滚动加载整个主页，只会审核和下载 `--selection` 中给出的作品。

## 输出文件

全量模式：

```text
downloads/<sec_user_id>/manifest.raw.json
downloads/<sec_user_id>/manifest.json
downloads/<sec_user_id>/manifest.rejected.json
downloads/<sec_user_id>/*.mp4
audio/<sec_user_id>/*.m4a
```

指定视频模式：

```text
downloads/<sec_user_id>/manifest.selected.raw.json
downloads/<sec_user_id>/manifest.selected.json
downloads/<sec_user_id>/manifest.selected.rejected.json
downloads/<sec_user_id>/*.mp4
audio/<sec_user_id>/*.m4a
```

## 主要流程实现概述

1. **启动 Chrome**
   - `douyin_export.py` 使用 Playwright 启动 `chrome-profile/` 对应的持久化 Chrome 上下文。
   - 首次运行需要用户在 Chrome 中登录抖音。
   - Cookie 通过 Playwright runtime context 读取，仅用于请求，不落盘到配置。

2. **采集候选作品**
   - 全量模式打开用户主页，滚动 `window` 和页面内可滚动容器。
   - 每轮提取页面中的 `/video/`、`/note/` 链接并写入 `manifest.raw.json`。
   - 指定模式直接从 `selected.txt` 或 `--selection` 构造候选 manifest。

3. **审核 manifest**
   - 对每个候选 `aweme_id` 获取作品详情。
   - 优先在已登录 Chrome 同源上下文中请求 Douyin Web 详情接口。
   - 如果接口失败，会打开视频页并尝试从页面内嵌 JSON 解析详情。
   - 过滤重复项、非主页作者、图文/非视频、缺少视频地址或详情获取失败的作品。

4. **下载视频**
   - 从作品详情中的 `video.bit_rate[].play_addr.url_list` 或 `video.play_addr.url_list` 取直链。
   - 使用 Python 标准库 `urllib` 带 Cookie、User-Agent、Referer 流式保存 mp4。
   - 已存在且大小大于 0 的视频会跳过，便于续跑。

5. **提取音频**
   - `video-audio` 模式下载完成后调用 `ffmpeg` 提取音频。
   - 优先使用系统 `ffmpeg`，否则使用 `imageio-ffmpeg` 提供的本地 ffmpeg。
   - `m4a` 默认使用音频流复制，避免重新压缩。

## 配置文件

可复制 `config.example.json` 为 `config.json` 后调整默认值。`config.json` 已被 `.gitignore` 排除，不应提交。

```json
{
  "user_url": "",
  "chrome_user_data_dir": "chrome-profile",
  "download_dir": "downloads",
  "audio_dir": "audio",
  "scope": "all",
  "selection_file": "selected.txt",
  "export": "video-audio",
  "audio_format": "m4a",
  "max_items": 0,
  "delay": 0.3,
  "use_proxy": false,
  "max_rounds": 180,
  "stable_rounds": 12,
  "scroll_pixels": 3600,
  "delay_ms": 1600
}
```

## 参考仓库

参考项目：

- [Evil0ctal/Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API)

主要参考内容：

- Douyin Web endpoint 形态。
- 作品详情数据结构。
- `a_bogus` / Web 参数相关实现思路。

本项目没有 import、启动或调用该仓库的部署服务。

## 注意事项

- 请遵守抖音平台规则和相关法律法规，仅导出你有权处理的内容。
- 抖音 Web 接口和页面结构可能变化，若详情获取失败，需要根据最新页面结构调整解析逻辑。
- 不要提交 `config.json`、`chrome-profile/`、`downloads/`、`audio/` 等本地数据。
