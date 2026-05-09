# AGENTS.md

## 基本约定

- 读取和写入文本文件时统一使用 UTF-8。
- 不要在回答、日志或文档中展开 Cookie 明文。
- `config.json`、`selected.txt`、`.vendor/`、`downloads/`、`audio/`、`chrome-profile/`、`__pycache__/` 已加入 `.gitignore`。
- `config.example.json` 和 `selected.example.txt` 是可提交的示例文件。
- 项目发布到 GitHub 时不要提交本地下载内容、浏览器 profile、cookie、音频、视频或缓存文件。

## 项目目标

DouyinHarbor 是本地运行的抖音用户主页视频导出工具。

当前实现不依赖已部署的 `Douyin_TikTok_Download_API` 服务；只参考其 Douyin Web 接口形态和实现思路。

核心能力：

- 任意抖音用户主页链接导出。
- 全部视频或指定视频导出。
- 程序启动项目专用 Chrome profile，并从运行时浏览器上下文读取登录态。
- 自动滚动主页采集候选作品。
- 自动审核 manifest，过滤错误或非目标视频。
- 视频统一保存到 `downloads/<sec_user_id>/`。
- 音频统一保存到 `audio/<sec_user_id>/`。

## 关键文件

```text
DouyinHarbor/
├─ douyin_export.py      统一入口，负责交互、Chrome、采集、审核、下载、音频提取编排。
├─ douyin_web_client.py  本地 Douyin Web 客户端和页面详情解析逻辑。
├─ extract_audio.py      ffmpeg 音频提取工具。
├─ config.example.json   示例配置，不包含 Cookie。
├─ selected.example.txt  指定视频输入示例。
├─ README.md             用户文档。
├─ requirements.txt      Python 依赖。
├─ config.json           本地配置，不提交。
├─ selected.txt          本地指定视频列表，不提交。
├─ chrome-profile/       项目专用 Chrome profile，不提交。
├─ downloads/            视频和 manifest 输出，不提交。
├─ audio/                音频输出，不提交。
├─ .vendor/              本地 vendor 依赖，不提交。
└─ __pycache__/          Python 缓存，不提交。
```

可提交的核心代码：

```text
douyin_export.py      统一入口，负责交互、Chrome、采集、审核、下载、音频提取编排。
douyin_web_client.py  本地 Douyin Web 客户端和页面详情解析逻辑。
extract_audio.py      ffmpeg 音频提取工具。
```

## 运行方式

交互式：

```powershell
python .\douyin_export.py
```

全部导出：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope all --export video-audio -y
```

指定视频：

```powershell
python .\douyin_export.py --user-url "https://www.douyin.com/user/MS4wLjAB..." --scope selected --selection .\selected.txt --export video -y
```

## 主要流程

1. Playwright 启动 `chrome-profile/` 持久化 Chrome。
2. 用户首次在 Chrome 中登录抖音。
3. 全量模式滚动主页采集 `/video/` 和 `/note/` 候选链接。
4. 指定模式只读取 `selected.txt` 或 `--selection` 给出的链接/ID，不滚动完整主页。
5. 审核阶段逐条获取作品详情，保留目标作者的视频作品。
6. 从详情里的 `video.play_addr.url_list` 或 `video.bit_rate[].play_addr.url_list` 获取直链。
7. 本地用 `urllib` 流式下载 mp4。
8. `video-audio` 模式用 ffmpeg 提取 m4a/mp3。

## 参考仓库

参考项目：

```text
https://github.com/Evil0ctal/Douyin_TikTok_Download_API
```

参考内容：

- Douyin Web endpoint 形态。
- 作品详情结构。
- Web 参数和签名相关实现思路。

不要把该项目作为运行时服务依赖；不要恢复旧的 API demo 脚本。
