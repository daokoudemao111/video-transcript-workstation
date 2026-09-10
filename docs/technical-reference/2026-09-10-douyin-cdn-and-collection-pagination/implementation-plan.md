# Douyin CDN and Deep-Page Collection Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让抖音视频在 Clash Fake-IP 环境中安全通过真实 CDN 校验，并让收藏夹第四页及后续页等待动态条目与封面加载完成。

**Architecture:** 下载器只向现有 URL 安全校验器传入三个精确的抖音 CDN 根域名，不改变全局网络安全策略。收藏夹继续使用已登录 Playwright 页面和 DOM 采集，但改为显式复位滚动位置、完整进度签名、较长稳定窗口与硬轮数上限。

**Tech Stack:** Python 3.11、pytest、Ruff、Playwright 页面 JavaScript、Node.js 行为测试、Vue 3/Vitest、Electron、PyInstaller、electron-builder、PowerShell。

## Global Constraints

- 只修改 `codex/deepseek-api-compatibility` 测试分支；用户验收前不合并 `main`。
- 不推送 GitHub，不发布公开版本。
- 不取消 SSRF 防护，不允许全部 `198.18.0.0/15` 地址。
- 不记录 Cookie、签名媒体 URL 或登录秘密。
- 本轮不修改 DeepSeek 文稿优化逻辑。
- 新安装包命名为 `视频文字稿工作台-0.1.0-localfix9-x64.exe`，不得覆盖 `localfix8`。

---

## File Map

- `backend/app/media/douyin_download.py`：定义抖音媒体下载专用可信 Fake-IP 根域名。
- `backend/tests/media/test_douyin_download.py`：验证新增 CDN、域名边界、私网拒绝及下载器传参。
- `backend/app/platforms/douyin.py`：执行收藏夹 DOM 动态采集和有界停止判断。
- `backend/tests/platforms/test_collections.py`：用 Node 行为夹具验证滚动复位、延迟增长、懒加载封面和终止上限。
- `docs/technical-reference/2026-09-10-douyin-cdn-and-collection-pagination/verification.md`：记录测试、安装包路径、大小、SHA256 与人工验收项。

---

### Task 1: 精确扩充抖音 CDN Fake-IP 安全例外

**Files:**
- Modify: `backend/tests/media/test_douyin_download.py`
- Modify: `backend/app/media/douyin_download.py`

**Interfaces:**
- Consumes: `temporary_download_info(..., trusted_fake_ip_domains: Sequence[str])` 及现有精确根域名/子域名判断。
- Produces: `_DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS == ('douyinvod.com', '365yg.com', 'amemv.com')`，仅供 `download_douyin()` 创建媒体信息快照时使用。

- [x] **Step 1: 写新增 CDN 的失败测试**

在 `backend/tests/media/test_douyin_download.py` 增加参数化测试，使用现有 `_resolve_with_addresses(['198.18.0.195'])`：

```python
@pytest.mark.parametrize(
    "host",
    [
        "v26-web.douyinvod.com",
        "v26-default.365yg.com",
        "api-play-hl.amemv.com",
        "api-hl.amemv.com",
    ],
)
def test_douyin_download_trusts_known_cdn_fake_ip_hosts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str,
) -> None:
    from app.media import douyin_download as module
    from app.platforms import download_info

    monkeypatch.setattr(
        download_info,
        "resolve_public_url",
        _resolve_with_addresses(["198.18.0.195"]),
    )
    payload = {"id": "12345678", "formats": [{"url": f"https://{host}/media.mp4"}]}
    with download_info.temporary_download_info(
        tmp_path,
        payload,
        "12345678",
        trusted_fake_ip_domains=module._DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS,
    ) as path:
        assert json.loads(path.read_text())["formats"][0]["url"] == payload["formats"][0]["url"]
```

把现有拒绝测试扩充为 `evil-365yg.com`、`365yg.com.evil.test`、`evil-amemv.com`、`amemv.com.evil.test`，并继续覆盖 `127.0.0.1`、`10.0.0.5` 和 `192.168.1.5`。

- [x] **Step 2: 运行测试确认 RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\media\test_douyin_download.py -k 'known_cdn_fake_ip_hosts or never_allows' -q
```

Expected: `365yg.com` 与 `amemv.com` 用例因 `UnsafeRedirectError` 失败；恶意域名和真实私网用例仍通过。

- [x] **Step 3: 写最小实现**

在 `backend/app/media/douyin_download.py` 仅修改常量：

```python
_DOUYIN_MEDIA_TRUSTED_FAKE_IP_DOMAINS = (
    "douyinvod.com",
    "365yg.com",
    "amemv.com",
)
```

不修改 `resolve_public_url` 的全局规则，也不增加 IP 网段级白名单。

- [x] **Step 4: 运行相关测试确认 GREEN**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\media\test_douyin_download.py backend\tests\platforms\test_security.py -q
& '.\.venv\Scripts\ruff.exe' check --no-cache backend\app\media\douyin_download.py backend\tests\media\test_douyin_download.py
```

Expected: 两条命令退出码均为 0，全部用例通过，Ruff 输出 `All checks passed!`。

- [x] **Step 5: 提交 Task 1**

```powershell
git add -- backend/app/media/douyin_download.py backend/tests/media/test_douyin_download.py
git commit -m "fix: trust current Douyin media CDN hosts"
```

---

### Task 2: 用有界状态驱动采集替换深页过早退出

**Files:**
- Modify: `backend/tests/platforms/test_collections.py`
- Modify: `backend/app/platforms/douyin.py`

**Interfaces:**
- Consumes: `DouyinCollectionProvider.list_videos(collection_id, page, page_size)` 和 Playwright `locator.evaluate_all()`。
- Produces: 接口返回类型不变；注入脚本必须先 `window.scrollTo(0, 0)`，使用 `stableRounds >= 8` 与 `min(max(30, page * 10), 60)` 的硬上限，并在目标页条目均有封面时提前成功。

- [x] **Step 1: 写延迟加载和滚动复位的失败行为测试**

在 `backend/tests/platforms/test_collections.py` 添加 Node 夹具测试。模拟页面初始 `scrollY = 900`，前 4 轮保持 30 个条目，第 5 轮起增加到 40 个且最后 10 个封面延迟出现。夹具需要记录 `scrollCalls`，并断言：

```python
assert result["scrollCalls"][0] == [0, 0]
assert result["round"] >= 5
assert len(result["cards"]) == 40
assert all(card["cover_url"] for card in result["cards"][30:40])
```

测试脚本中的 DOM 模拟必须提供以下状态：

```javascript
global.window = {
  scrollY: 900,
  scrollTo: (x, y) => {
    scrollCalls.push([x, y]);
    global.window.scrollY = y;
    if (y > 0) round += 1;
  },
};
global.document = {
  documentElement: { scrollHeight: 1000 },
  querySelectorAll: () => currentRoundCards().map(makeElement),
};
```

再增加真正到底测试：固定少于目标页的条目和固定 `scrollHeight`，断言脚本在 8 个稳定轮次后结束，且轮次明显小于硬上限；这样同时验证不会永久等待。

- [x] **Step 2: 运行测试确认 RED**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\platforms\test_collections.py -k 'delayed_deep_page or bounded_stable_end' -q
```

Expected: 现有脚本未先滚动到顶部，并在第 3 个稳定轮次提前退出，因此至少一个新增测试失败。

- [x] **Step 3: 实现滚动复位、完整签名和有界停止条件**

在 `backend/app/platforms/douyin.py` 的 `read_cards()` 中设置：

```python
target_count = page * page_size
target_start = (page - 1) * page_size
max_rounds = min(max(30, page * 10), 60)
stable_round_limit = 8
```

把注入脚本的核心控制流改为以下结构，并保留现有 `meaningful()`、Map 合并和元数据回填逻辑：

```javascript
window.scrollTo(0, 0);
await new Promise((resolve) => setTimeout(resolve, 200));
let stableRounds = 0;
let previousSignature = '';

for (let round = 0; round < MAX_ROUNDS; round += 1) {
  // 扫描当前 DOM；相同 href 的非空 title/author/cover_url 覆盖空值。
  const values = [...cards.values()];
  const coveredCount = values.filter((card) => Boolean(card.cover_url)).length;
  const targetCards = values.slice(TARGET_START, TARGET_COUNT);
  if (cards.size >= TARGET_COUNT &&
      targetCards.length === TARGET_COUNT - TARGET_START &&
      targetCards.every((card) => Boolean(card.cover_url))) break;

  const elements = [...document.querySelectorAll("a[href*='/video/']")];
  const lastHref = meaningful(elements.at(-1)?.href);
  const scrollHeight = document.documentElement.scrollHeight;
  const atBottom = window.scrollY + window.innerHeight >= scrollHeight - 2;
  const signature = JSON.stringify([
    cards.size, coveredCount, scrollHeight, window.scrollY, lastHref, atBottom,
  ]);
  stableRounds = signature === previousSignature ? stableRounds + 1 : 0;
  if (stableRounds >= STABLE_ROUND_LIMIT && atBottom) break;
  previousSignature = signature;
  window.scrollTo(0, scrollHeight);
  await new Promise((resolve) => setTimeout(resolve, 800));
}
```

把 `MAX_ROUNDS`、`TARGET_START`、`TARGET_COUNT` 和 `STABLE_ROUND_LIMIT` 替换为 Python f-string 注入的整数。测试夹具补充 `window.innerHeight`，避免 `atBottom` 依赖未定义值。不得根据只有条目数/封面数的 3 轮静止直接退出。

- [x] **Step 4: 运行收藏夹测试确认 GREEN**

Run:

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\platforms\test_collections.py -q
& '.\.venv\Scripts\ruff.exe' check --no-cache backend\app\platforms\douyin.py backend\tests\platforms\test_collections.py
```

Expected: 全部收藏夹测试通过，Ruff 输出 `All checks passed!`。

- [x] **Step 5: 提交 Task 2**

```powershell
git add -- backend/app/platforms/douyin.py backend/tests/platforms/test_collections.py
git commit -m "fix: wait for Douyin deep collection pages"
```

---

### Task 3: 全量回归、技术记录与 localfix9 安装包

**Files:**
- Create: `docs/technical-reference/2026-09-10-douyin-cdn-and-collection-pagination/verification.md`
- Create: `.runtime/build/release/视频文字稿工作台-0.1.0-localfix9-x64.exe`

**Interfaces:**
- Consumes: Task 1 与 Task 2 的已提交实现，以及现有项目测试/打包脚本。
- Produces: 可由用户独立安装测试的 `localfix9`，以及不含秘密的可复核验证记录。

- [x] **Step 1: 运行聚焦和全量后端检查**

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\media\test_douyin_download.py backend\tests\platforms\test_collections.py -q
& '.\.venv\Scripts\python.exe' -m pytest backend\tests -q
& '.\.venv\Scripts\ruff.exe' check --no-cache backend
```

Expected: 三条命令退出码均为 0；记录实际测试数量和耗时，不预填通过数量。

- [x] **Step 2: 运行前端与桌面回归**

```powershell
& npm.cmd --prefix frontend test -- --run
& npm.cmd --prefix frontend run build
& npm.cmd --prefix desktop test -- --run
& npm.cmd --prefix desktop run typecheck
```

Expected: 四条命令退出码均为 0；前端 Vitest/build 与桌面 Vitest/TypeScript 检查全部成功。

- [x] **Step 3: 构建后端和桌面安装包**

先运行仓库构建脚本和桌面包自检：

```powershell
& '.\scripts\build-desktop.ps1' -Installer
& '.\scripts\test-desktop.ps1' -ReleaseRoot '.runtime\build\release'
```

Expected: PyInstaller、electron-builder 和桌面包自检退出码均为 0，`test-desktop.ps1` 返回 `ok=True`。

构建脚本生成通用的 `视频文字稿工作台-0.1.0-x64.exe`。用显式路径创建 `localfix9`；如目标已经存在则停止，绝不覆盖未知文件：

```powershell
$sourceInstaller = 'E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-x64.exe'
$localfix9Installer = 'E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix9-x64.exe'
if (Test-Path -LiteralPath $localfix9Installer) {
    throw "localfix9 already exists: $localfix9Installer"
}
Copy-Item -LiteralPath $sourceInstaller -Destination $localfix9Installer
```

Expected artifact:

```text
E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix9-x64.exe
```

- [x] **Step 4: 执行包自检并计算哈希**

复用现有安装包自检脚本/流程，确认安装包内后端能启动、健康检查成功，且打包后的后端包含本轮提交。计算：

```powershell
Get-Item -LiteralPath 'E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix9-x64.exe' | Select-Object FullName, Length
Get-FileHash -Algorithm SHA256 -LiteralPath 'E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix9-x64.exe'
```

Expected: 文件存在、大小大于 0、SHA256 为 64 位十六进制值，自检退出码为 0。

- [x] **Step 5: 写验证记录并提交**

`verification.md` 必须记录：分支/提交范围、每条测试命令和实际结果、安装包绝对路径/大小/SHA256、未发送或记录登录秘密、用户人工验收四项、未合并 `main`、未推送 GitHub。

```powershell
git add -- docs/technical-reference/2026-09-10-douyin-cdn-and-collection-pagination/verification.md
git commit -m "docs: verify Douyin CDN and collection fixes"
```

- [ ] **Step 6: 交付用户测试，不合并 main**

向用户提供 `localfix9` 绝对路径和 SHA256，并要求验证原失败视频能越过 10%、完成转录，以及收藏夹第四页后封面。只有用户明确确认通过后，才进入分支收尾和合并决策。
