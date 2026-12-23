# 给 Gemini 的 uni-app 视觉重构命令

请在 `D:\部署千问\anchor-app` 中重构智能体助播 App 的视觉层。

## 目标

参考现有微信小程序的信息架构和操作路径，重新设计一套更适合独立 App 的移动端界面。

当前 App 面向个人主播，核心场景是两部手机协同工作。

- 发声手机负责外放主话术和互动语音
- 控制手机负责选择话术、开始、暂停、继续和结束
- 两部手机登录同一个账号
- 用户使用兑换码获得算力时长
- 主话术优先使用预先生成的音频
- 欢迎、关注、点赞和评论问答继续保留
- App 后续会提交 Android 和 App Store

界面可以重新设计，不要求像微信小程序逐像素复制。请保留小程序中清晰的业务层级、卡片式信息组织和底部导航体验。

## 必须先阅读的文件

- `src/pages/home/index.vue`
- `src/pages/home/studio.css`
- `src/pages/home/RoomPanel.vue`
- `src/pages/home/ClonePanel.vue`
- `src/services/studio.ts`
- `src/services/api.ts`
- `src/services/model.ts`
- `src/services/native.ts`
- `src/uni_modules/anchor-audio`
- `docs/架构与验收.md`

如需参考原小程序布局，请阅读以下文件。

- `D:\部署千问\anchor-project\anchor\mini-ui.js`
- `D:\部署千问\anchor-project\anchor\mini-ui.css`
- `D:\部署千问\anchor-project\anchor\style.css`

## 业务安全边界

只修改视觉层、布局层和组件拆分方式。必须保留现有业务状态和调用。

以下对象不能改名、删除或改成模拟数据。

- `useStudio()`
- `s.account`
- `s.wallet`
- `s.settings`
- `s.voices`
- `s.scripts`
- `s.selected`
- `s.files`
- `s.batch`
- `s.role`
- `s.device`
- `s.state`
- `s.logs`
- `s.busy`
- `s.error`
- `s.refresh()`
- `s.login()`
- `s.logout()`
- `s.redeem()`
- `s.save()`
- `s.bind()`
- `s.saveScript()`
- `s.generate()`
- `s.cancel()`
- `s.connect()`
- `s.control()`
- `s.simulate()`
- `s.run()`

必须继续支持以下业务入口。

- 登录和注册
- 用户协议和隐私政策
- 兑换码兑换
- 模板音色选择
- 声纹授权与录音
- 话术管理
- 预生成音频
- 直播间绑定
- 设备管理
- 双机配对
- 互动设置
- 播放设置
- 开始播报
- 暂停播报
- 继续播报
- 结束直播
- 退出登录

## 视觉要求

- 适配 Android 小屏、全面屏和 iPhone 安全区域
- 首页突出当前平台、当前话术、音色、算力余额和设备连接状态
- 发声端和控制端必须有明显角色标识
- 连接状态、正在准备、播放中、已暂停、已结束、离线和错误状态需要一眼可见
- 重要操作保留确认反馈
- 表单、滑块、开关、弹窗和长文本编辑要适合触摸
- 话术编辑器需要保留标题、正文、字数和重新生成音频提示
- 预生成任务需要展示排队、生成中、已完成、失败和取消状态
- 兑换页面需要展示卡密输入框、剩余时长、有效期和已激活卡片
- 设备页面需要展示六位配对码、当前角色、在线状态和断开操作
- 播放底部操作栏在小屏上不能遮挡内容
- 颜色可以重新定义，但错误、警告和成功状态要保持语义清晰
- 不要为了视觉效果隐藏真实错误、接口状态或空数据

## 明确禁止

- 不要修改 `src/services/api.ts`
- 不要修改 `src/services/studio.ts`
- 不要修改 `src/services/native.ts`
- 不要修改 `src/uni_modules/anchor-audio`
- 不要修改 `backend`
- 不要把接口调用移入视觉组件
- 不要引入假账号、假话术、假音色、假算力或假播放状态
- 不要把错误文字替换成“暂无数据”
- 不要删除隐私弹窗、用户协议或隐私政策
- 不要把发声端和控制端合并成同一个角色
- 不要改变 AppID、应用名称、版本号、Logo 和正式接口地址
- 不要执行生产服务器部署、数据库迁移或重启服务

## 建议的组件拆分

可以在 `src/pages/home/components/` 下新增视觉组件。

- `AppHeader.vue`
- `BroadcastStatusCard.vue`
- `VoiceCard.vue`
- `ScriptCard.vue`
- `DeviceRoleCard.vue`
- `QuotaCard.vue`
- `InteractionSummary.vue`
- `BottomActionBar.vue`
- `MyAccountPanel.vue`
- `SettingsSection.vue`

组件只接收 `props` 和触发事件。业务动作仍由 `index.vue` 调用 `s.run()` 处理。

## 完成标准

完成后运行以下命令。

```powershell
Set-Location D:\部署千问\anchor-app
npm.cmd run check
npm.cmd test
npm.cmd run build:app
```

如果修改了布局，请同时检查以下页面。

- 未登录页
- 首页直播页
- 我的页面
- 设备管理
- 话术管理
- 互动设置
- 播放设置
- 算力卡兑换
- 用户协议
- 隐私政策

最后输出修改文件清单、视觉变化说明、业务调用保留说明和三个命令的执行结果。
