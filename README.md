# 卫途 · 公共卫生职业导航

## 运行
直接用现代浏览器打开 index.html（不需要安装依赖）。如浏览器限制本地存储，可在本地启动静态服务器：`python -m http.server 8000`，再访问 `http://localhost:8000`。网站不需要任何第三方 JS 或字体。

## 发布到 ChatGPT Sites
在 ChatGPT 网页版 Work 或桌面版 Work/Codex 中，上传本压缩包，并输入：
“@Sites 请读取压缩包，保留现有界面与功能，实际创建一个 Site。将 jobs.json 导入可持久化数据库，使用稳定岗位 ID 及来源链接+单位+岗位作为去重依据；公开访问仅允许读取，维护入口仅授权管理员使用。个人收藏和进度保留在本机。对来源网页建立每日增量采集和人工核验队列；不将采集线索直接标为已核验，不猜测截止日期，不伪造招聘数据。完成测试并部署，提供实际生成的访问网址。”
部署后检查访问权限、公开读取、管理员写权限、持久化和定时任务执行日志，再选择公开发布。当前文件尚未部署；无后台服务或定时任务。
官方文档：https://help.openai.com/zh-hans-cn/articles/20001339-creating-and-using-chatgpt-sites

## 数据维护
jobs.json 为初始岗位数据，index.html 内置相同数据，便于单文件离线运行。共享数据更新时修改 jobs.json，然后运行 `python sync_data.py`，重新部署 index.html。网站内导入 JSON 只影响本机，新增记录标为待人工核验；重复的已有记录不覆盖。不要将网站内个人记录上传公开网站。
字段：id（稳定 ID）、title（岗位）、org（招聘方）、province、city、degree（可报考学历数组，附加条件以原文为准）、major、category、type、deadline（YYYY-MM-DD 或空）、published、checked、verification、count、note、url（原文 HTTPS/HTTP）。已查阅官方原文不意味着仍有名额；过期判断基于中国日期。无确切截止日则留空。

## 建议的每日更新流程（未运行）
官方来源 → 提取可追溯记录 → 与现有记录去重 → 待人工复核队列 → 人工核对原文及变动 → 发布；保留查阅时间与历史版本。不要绕过登录或访问限制；无法核实的保留待核验状态。对已下线公告标注状态，勿猜测。

## 测试
使用 Chromium + Playwright 在隔离环境中将 HTML 注入页面进行测试。测试通过：搜索、组合筛选、重置、收藏、详情、对比、模拟存储写入、CSV/JSON 导出、JSON 导入去重、390px 移动端无横向溢出、无 JS 错误。环境禁止文件和 HTTP URL 导航，因此未测试真实浏览器跨刷新持久化、真实网络部署、定时采集和多人共享。test_site.py 为测试脚本；需要 Python Playwright 与 Chromium。
