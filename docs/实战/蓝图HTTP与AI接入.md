# DRG 纯蓝图 HTTP：AI 对话、翻译与在线查询

[文档索引](../README.md) · [零售资产分析](../reference/资产分析.md) · [HUD 与结算](../tutorials/HUD与结算.md)

**结论：当前 Win64 零售版能通过蓝图下载图片，未找到能自填 URL、请求体并读取响应正文的通用 HTTP POST 节点。** 如果玩家只安装一个 PAK，建议由自有服务端调用第三方 API。公开查询可以在游戏里选条目；自由文本先在网页提交。若必须直接从游戏输入框发送私密文本，现有纯蓝图路径不够用。

这是研究和选型记录，不是已发布的 HTTP 库。这里的「纯蓝图」指玩家端不安装额外 DLL、UE4SS 或本地代理，不代表无需服务端。

## 按需求选路线

| 需求 | 建议的输入与请求方式 | 结果展示与限制 |
|---|---|---|
| 查武器、怪物、超频或已翻译的术语 | 蓝图选择公开条目 ID 和语言，GET 已有结果；网关负责数据源适配 | 直接显示排版好的 PNG；不必把图片再解成文本 |
| AI 多轮对话、翻译玩家自己输入的一段话 | 从游戏打开网页，玩家确认后由网页 HTTPS POST 到网关，网关再调用第三方 API | 先在网页展示；需要回到 HUD 时再验证安全的会话配对和结果读取 |
| 在 UMG 输入框直接提交，或在游戏内显示流式回复 | 需要能发送带正文请求并处理响应的客户端扩展 | 不再是单 PAK；普通图片下载节点没有流式文本回调 |

**不要将「服务端能 POST」误解成「游戏已能上传正文」。** 网关解决的是网关到第三方这一段。GET 只读已生成的结果，不让一次图片请求、刷新或重试重复触发付费生成。

## 单 PAK 推荐设计（未完成零售联调）

```text
公开查询：游戏选条目 → GET 公开结果图 → Download Image → 本地 UMG
自由输入：游戏打开网页 → 玩家提交文本 → HTTPS POST 到自有网关
                                        ↓
                              第三方 AI / 翻译服务
                                        ↓
                              网页显示回答或译文
```

- **网页入口**：[OpenURLInOverlay](../../Source/FSD/Public/FSDOnlineSystemUtils.h#L36)、[OpenURLInSteamBrowser](../../Source/FSD/Public/FSDSteamUtils.h#L19) 或 [OpenURLInExternalBrowser](../../Source/FSD/Public/FrontendBlueprintLibrary.h#L14)。前者的[关闭委托](../../Source/FSD/Public/OnShowWebUrlClosedBPDelegate.h#L5)只声明了 `LastURL`，不是 HTTP 正文，也不能证明用户已提交、已登录或回答已生成。Steam Overlay 可用性和关闭回调需在零售版实测。
- **服务端**：固定可调用的服务和操作，第三方 API Key 只保存在服务端。对付费生成做鉴权、限额、超时和重复提交保护。不要把网关做成可转发任意地址的代理。
- **隐私**：不把提示词、聊天原文、API Key 或长期凭据放进 URL、PAK 或日志。不默认上传队友聊天。翻译前说明接收方、发送范围和用途，取得相关玩家同意。
- **私有回答回传**：浏览器登录不代表游戏的图片请求带有同一会话。仅有任务编号不等于有权读取。未验证客户端绑定、读取授权、过期和防串号之前，私有内容只在网页显示。需要可靠鉴权而图片节点无法提供时，改用客户端扩展。

## 两种 PNG 返回方式

### 让玩家看：服务端直接排版

服务端将回答绘制为真正可阅读的图片。蓝图用 `Download Image → OnSuccess(Texture2DDynamic) → Image.SetBrushFromTextureDynamic`，无需 DRGLib、JSON 解析或逐像素读回。适合图鉴、说明卡片和只需阅读的译文。代价是文字不能直接复制、搜索或交给 `TextBlock` 自动重排；字号、换行和分页要在排版时处理。

**零售静态证据**：原版 `/Game/UI/Menu_StartScreen/UI_InfoScreen_WebStreamedBanner` 已使用这条图片展示路径。可在工程根目录用本机零售 PAK 复核：

```powershell
./modkit.cmd analyze /Game/UI/Menu_StartScreen/UI_InfoScreen_WebStreamedBanner --kms
```

在输出的 `blueprint.kms` 中沿 `DownloadImage` 的 `OnSuccess` 追到 `SetBrushFromTextureDynamic`。这只能证明游戏使用了该节点链，不表示自建网关、AI 请求或长文本卡片已通过实机验证。

### 让蓝图读：用像素携带少量数据

#### 如何将 JSON 放进图片

服务端返回真正的无损 PNG，不是给 JSON 换扩展名或 `Content-Type`。以不含空格和换行的 `[307,481]` 为例，9 个 ASCII 字节恰好填满一张 3×1 的 RGB 图片。每个通道存一个字节，按从左到右、每像素 R → G → B 的顺序写入。

| 像素坐标 (X, Y) | R | G | B | 对应字符 |
|---|---:|---:|---:|---|
| (0, 0) | 91 | 51 | 48 | `[30` |
| (1, 0) | 55 | 44 | 52 | `7,4` |
| (2, 0) | 56 | 49 | 93 | `81]` |

蓝图以同样的顺序读出通道，把三个片段拼回 `[307,481]`，再解析出数值 `307` 和 `481`。这里存的是字符编码，例如 `51` 表示字符 `3`，不是直接把数字 `307` 写入一个通道。

#### RGB 理论容量

按每通道 8 位、不用 Alpha 计算：**容量（字节）= 宽 × 高 × 3**。这是像素能携带的原始字节数，不是压缩后的 PNG 文件大小。若另存长度或校验信息，需要扣除相应空间。

| 图片分辨率 | RGB 数据容量（1 KiB = 1,024 字节） | 逐像素读完整图的次数 |
|---|---:|---:|
| 1×1 | 3 字节 | 1 |
| 8×8 | 192 字节 | 64 |
| 16×16 | 768 字节 | 256 |
| 32×32 | 3 KiB（3,072 字节） | 1,024 |
| 64×64 | 12 KiB（12,288 字节） | 4,096 |
| 128×128 | 48 KiB（49,152 字节） | 16,384 |

**容量不是性能指标。** 实验只读了 3 个像素。`Read Render Target Pixel` 可能让游戏线程等待 GPU，不能据此认为读取 16,384 个像素也能流畅运行。只给玩家看长文时，优先直接显示排版好的图片。

#### 实际使用的蓝图节点

| 蓝图节点或操作 | 实验中的用途 |
|---|---|
| `Download Image` | 发起 HTTP GET；`OnSuccess` 返回 `Texture2DDynamic`，`OnFail` 停止处理。 |
| `Create Render Target 2D` | 创建与图片同尺寸的 3×1 渲染目标，格式为 `RTF_RGBA16f`。 |
| `Begin Draw Canvas to Render Target` | 取得 `Canvas`、尺寸和本次绘制的 `Context`。 |
| `Draw Texture` | 将下载纹理按原尺寸画满画布，使用白色、不透明混合，避免缩放或着色改变数值。 |
| `End Draw Canvas to Render Target` | 传入前面取得的 `Context`，结束绘制后再读像素。 |
| `Read Render Target Pixel` | 固定 `Y = 0`，按 `X = 0, 1, 2` 读取三个 `FColor`。 |
| `Break Color`（实验中拆分 `FColor` 输出引脚） | 按名称取 R、G、B 三个字节，忽略 A。 |
| `To Int (Byte)` → `Get Substring` | 把字节值转为整数，用作预制字符表的起始索引，取 1 个字符。 |
| `Append` | 依次追加字符，还原 JSON 字符串。 |
| `Release Render Target 2D` | 最后一个像素读完后释放渲染目标。 |
| `FromString` → `GetArray` → `GetNumber` | 调用 DRGLib 的 `LIB_F_JSON.FromString`，检查解析成功、数组长度为 2，再读取并检查两个数值。 |

只有最后一行的 JSON 解析和取值使用社区 DRGLib，其余操作均为 UE4 原生能力。`Get Substring` 本身不是字节解码器：实验的字符表只覆盖数字和所需标点、空格，不能直接解码中文 UTF-8。

**只传固定数值时，可以省去 JSON 和 DRGLib。** 例如双方约定一个像素的 R、G、B 分别表示三个 `0～255` 的整数，蓝图拆分颜色后就能直接取值。超出 255 的数要另约定多字节顺序。这是简化方案，不是下表的 JSON 实验结果。

#### GET 与 JSON 解析对照

**UE 4.27.2 编辑器实测**：本地回环 HTTP 服务，Win64、RTX 3090，DX11 和 DX12 各跑四次真实 GET。服务端八次都返回 HTTP 200。临时 Commandlet 负责生成、启动和检查蓝图，下载、绘制、读回及解析在蓝图执行。

| 服务端响应 | DX11 与 DX12 的蓝图结果 |
|---|---|
| `application/json`，正文 `[307,481]` | `OnFail`，无正文可读 |
| PNG 携带 `[307,481]` | 还原原文，解析出 `307` 和 `481` |
| PNG 携带 `[42,9.25]` | 还原原文，解析出 `42` 和 `9.25` |
| PNG 携带 `[307,481,` | 图片下载成功，原文还原成功，JSON 解析拒绝 |

`OnFail` 不等于服务端没收到请求，`OnSuccess` 也不代表数据合法。UE 4.27 的 `AsyncTaskDownloadImage.cpp` 使用 GET，尝试 PNG、JPEG、BMP 解码，只向蓝图交付纹理，不暴露状态码、响应头或原始字节。实验没有覆盖变长消息、中文 UTF-8 字节传输、其他显卡或零售版回读。临时服务和实验工程已清理。

## 为什么不能直接调用原生 POST

**静态分析基线**：DRG Steam Build `27475788`，Win64，`FSD-Win64-Shipping.exe` SHA-256 `ab574bf628e9d1005fc185ef00c1b020702a959961576c64e6252d1d8ca54158`。本次用 `ghidra_cli` 反编译候选函数，结合 UE 4.27 的 `FFunctionParams`、类注册和调用关系复核。匹配 14,894 个函数反射描述（含委托签名），其中 10,783 个带 `BlueprintCallable`。未向游戏官方服务发送请求。

| 候选 | 核查结果 |
|---|---|
| 两套原生 JSON POST 辅助函数 | 分别接受字符串或字节数组正文，内部能设置请求方法、地址和内容，但没有注册为蓝图函数。读取对象字段不等于能调用原生函数。 |
| [HttpUtilityLibrary](../../Source/FSD/Public/HttpUtilityLibrary.h) | 零售类注册表中函数数为 0，并非仅 SDK 缺少声明。 |
| [FSDEventManager.RequestSeasonEndTime](../../Source/FSD/Public/FSDEventManager.h#L64) | 受保护的业务接口，内部走 POST；[回调](../../Source/FSD/Public/OnRequestSeasonEndTimeCompleteDelegate.h)只给出日期和成功标志。 |
| [CommunityGoalWrapper.InitializeGoalTierTargetValues](../../Source/FSD/Public/CommunityGoalWrapper.h#L79) | 可间接发起特定查询，传入社区目标对象，不能自填 URL 和正文。 |
| [FSDJsonObject](../../Source/FSD/Public/FSDJsonObject.h) 与 [FSDTelemetry.SubmitJSONObject](../../Source/FSD/Public/FSDTelemetry.h#L22) | 前者可构造 JSON 并 `AsString` 序列化；后者提交遥测事件，不提供自定义目的地址或响应正文。返回 `true` 不证明 HTTP 成功。 |
| `TwitterIntegrationBase.TwitterRequest` | 签名含 URL 和请求方法，但没有 `BlueprintCallable` 标记，Win64 实际实现直接返回 `false`。 |
| [WebBannerStreamer.DownloadConfig](../../Source/FSD/Public/WebBannerStreamer.h#L23) 与 [BannerMetadata.DownloadMetadata](../../Source/FSD/Public/BannerMetadata.h#L26) | 分别返回预定义横幅字段和 GUID。后者的字符串是元数据键的一部分，不是自定义 URL。 |

换版本时先比对构建和指纹，再查反射标记、参数来源及回调。`./modkit.cmd sdk SubmitJSONObject` 只能核签名；在 EXE 中看到 `POST` 字符串也不能证明有通用蓝图节点。

## 下一次零售验证顺序

1. 在隔离副本中先拿公开条目做对照：同一内容分别返回 JSON 和 PNG，记录服务端请求、蓝图回调及实际 HUD。断网、坏图、超时后不能残留旧结果。
2. 用上表的四个样本复核零售版 DX11 / DX12。确需字符串时再测中文、变长、截断、颜色偏差及读回耗时；只显示图片则检查清晰度、缩放和长文分页。
3. 验证网页打开、取消、提交、关闭和 Overlay 禁用。用非敏感测试文本确认重复操作不会重复计费；私有结果须验证不同会话间不能互读，过期后不能重取。
4. 在请求途中关闭窗口、中止任务、回站并同进程再进洞。按[退场检查](../reference/编辑器分析.md)停止轮询、忽略过期回调、释放纹理引用；旧任务的回答不能出现在新任务或其他玩家的 HUD 上。
