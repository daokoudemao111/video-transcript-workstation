# 优化稿质量与登录检查诊断实现计划

## 1. 优化稿质量

- [x] 在 optimization client/types 测试中增加占位符拒绝及完整重生成测试，先观察失败。
- [x] 增加有意义文字校验；generate 在首次失败时使用原始 prompt 完整重生成，第二次失败返回明确错误。
- [x] 沿用并验证 service/repository 的失败不保存、分块成功结果不重复请求行为。

## 2. 登录检查

- [x] 在 session、session API 和前端测试中覆盖账号页兼容回退及安全原因消息，先观察失败。
- [x] 增加平台检查 URL、安全检查原因与查询接口；无法确认继续保留 Cookie。
- [x] 前端显示后端返回的检查消息，并保留 cached 收藏夹访问能力。

## 3. 验证与交付

- [x] 运行相关测试、scripts/test.ps1、桌面测试/typecheck和只读诊断；环境门禁失败另记 verification.md。
- [x] 独立代码评审并处理所有 Critical/Important 问题。
- [x] 生成新本地安装包，检查内容和哈希；写 verification.md。
- [ ] 提交当前测试分支；不合并 main、不推送 GitHub。
