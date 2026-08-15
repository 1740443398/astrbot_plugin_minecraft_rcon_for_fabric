# astrbot_plugin_minecraft_rcon_for_fabric

通过 RCON 协议远程管理 Minecraft Fabric 服务器，支持 OP 权限控制台命令执行、QQ 群与 MC 服务器双向消息互通、QQ 群员绑定游戏角色等功能。

> [!NOTE]
> 这是 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 的插件。
>
> [AstrBot](https://github.com/AstrBotDevs/AstrBot) 是一个 agentic 助手，适用于个人和群聊场景。支持部署在 QQ、Telegram、飞书、钉钉、Slack、LINE、Discord、Matrix 等数十个主流即时通讯平台。

## 功能

- **OP 控制台命令** — 管理员在 QQ 群中直接执行 MC 服务器控制台命令
- **QQ ↔ MC 消息互通** — 双向实时转发聊天消息
- **角色绑定** — QQ 号绑定 Minecraft 游戏角色，消息互通时显示绑定信息
- **玩家动态通知** — 玩家上下线时自动通知到 QQ 群
- **在线玩家查询** — 随时查看服务器在线玩家列表
- **配置热更新** — 所有配置项可通过 QQ 群指令实时修改，无需重启

## 前置要求

1. Minecraft Fabric 服务器已开启 RCON
2. 在 `server.properties` 中配置：

```properties
enable-rcon=true
rcon.port=25575
rcon.password=你的密码
```

3. 如果你需要使用 MC → QQ 消息转发，还需要配置日志文件路径（`log_path`）

## 安装

将 `astrbot_plugin_minecraft_rcon_for_fabric` 文件夹放入 AstrBot 的 `data/plugins/` 目录，然后重启 AstrBot 或重载插件。

## 配置

### 方式一：WebUI 面板配置

在 AstrBot 管理面板的插件配置页面找到「Minecraft RCON 管理」插件，填写以下配置项：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `rcon_host` | string | `127.0.0.1` | MC 服务器 RCON 地址 |
| `rcon_port` | int | `25575` | RCON 端口 |
| `rcon_password` | string | 空 | RCON 密码 |
| `server_name` | string | `MC Server` | 服务器显示名称 |
| `log_path` | string | 空 | MC 服务器日志文件路径，用于 MC→QQ 消息监听 |
| `bridge_enabled` | bool | `true` | 是否启用消息桥接 |
| `auto_forward` | bool | `true` | 是否自动转发群消息到 MC |
| `bridge_group_id` | string | 空 | 消息互通绑定的群号，留空则在所有群生效 |
| `bridge_whitelist` | string | 空 | 互通白名单，格式 `group:群号,group:群号,user:QQ号`（逗号分隔），配置后仅白名单内条目可互通 |

### 方式二：QQ 群指令配置

管理员可在群内使用 `/mc set` 命令实时修改配置（见下方命令说明）。

## 命令

所有命令以 `/mc` 开头，在 QQ 群中发送。

### 角色绑定

| 命令 | 用法 | 说明 |
|------|------|------|
| `/mc bind` | `/mc bind Slate_xd` | 绑定当前 QQ 号到 Minecraft 游戏角色 |
| `/mc unbind` | `/mc unbind` | 解绑当前 QQ 号 |
| `/mc info` | `/mc info` | 查看自己的绑定信息 |

### 消息互通

| 命令 | 用法 | 说明 |
|------|------|------|
| `/mc say` | `/mc say 大家好，欢迎来到服务器！` | 发送消息到 MC 服务器 |

绑定角色后，在群中直接发送普通消息（不以 `/` 开头），消息会自动转发到 MC 服务器。

### 互通白名单（仅管理员）

白名单支持多个群和用户，且每个条目可**单独控制互通状态**。条目持久化存储在 `data/minecraft_rcon/mc_whitelist.json`。

| 命令 | 用法 | 说明 |
|------|------|------|
| `/mc whitelist list` | `/mc whitelist list` | 查看所有白名单条目及状态 |
| `/mc whitelist group` | `/mc whitelist group 123456 on` | 启用/禁用群互通 |
| `/mc whitelist user` | `/mc whitelist user 10001 off` | 启用/禁用用户互通 |
| `/mc whitelist rm` | `/mc whitelist rm group 123456` | 从白名单移除群 |
| `/mc whitelist rm` | `/mc whitelist rm user 10001` | 从白名单移除用户 |

> 提示：`bridge_whitelist` 配置用于声明初始白名单条目（`group:群号,user:QQ号`），之后可用 `/mc whitelist` 命令逐个控制每个条目的启用/禁用状态，无需改配置。

### 服务器管理（仅管理员）

| 命令 | 用法 | 说明 |
|------|------|------|
| `/mc cmd` | `/mc cmd list` | 以 OP 权限执行控制台命令 |
| `/mc online` | `/mc online` | 查看在线玩家列表 |
| `/mc status` | `/mc status` | 查看服务器连接状态 |
| `/mc set` | `/mc set rcon_port 25575` | 修改配置项 |
| `/mc reload` | `/mc reload` | 重载 RCON 连接 |
| `/mc help` | `/mc help` | 显示帮助信息 |

### `/mc cmd` 常用命令示例

`/mc cmd` 后面直接跟 MC 服务器控制台命令（**不需要**加 `/` 前缀），例如：

| 命令 | 说明 |
|------|------|
| `/mc cmd list` | 查看在线玩家 |
| `/mc cmd op <玩家名>` | 给玩家 OP 权限 |
| `/mc cmd deop <玩家名>` | 取消玩家 OP 权限 |
| `/mc cmd ban <玩家名>` | 封禁玩家 |
| `/mc cmd unban <玩家名>` | 解除封禁 |
| `/mc cmd kick <玩家名>` | 踢出玩家 |
| `/mc cmd give <玩家名> <物品> <数量>` | 给玩家物品 |
| `/mc cmd say <消息>` | 服务器广播消息 |
| `/mc cmd tp <玩家A> <玩家B>` | 传送玩家 |
| `/mc cmd weather clear` | 设置天气 |
| `/mc cmd time set day` | 设置时间 |
| `/mc cmd tellraw @a {"text":"消息"}` | 发送自定义消息 |

> 提示：`/mc cmd` 和 `/mc cmd /` 两种写法都支持，插件会自动去掉前导 `/`。

### 可配置项（`/mc set`）

```
rcon_host       — MC 服务器 RCON 地址
rcon_port       — RCON 端口
rcon_password   — RCON 密码
server_name     — 服务器显示名称
log_path        — 日志文件路径（用于 MC→QQ 消息监听）
bridge_enabled  — 是否启用消息桥接（true/false）
auto_forward    — 是否自动转发群消息到 MC（true/false）
bridge_group_id — 消息互通绑定的群号
bridge_whitelist — 互通白名单（group:群号,user:QQ号，逗号分隔）
```

## 消息互通流程

```
QQ 群员发消息
    │
    ├─ 已绑定角色 ──→ RCON 执行 /tellraw ──→ MC 服务器在线玩家看到
    │
    └─ 未绑定角色 ──→ 消息不转发

MC 玩家发消息
    │
    ├─ 日志监听开启 ──→ 解析日志文件 ──→ 转发到 QQ 群
    │
    └─ 日志监听关闭 ──→ 无法转发
```

## 注意事项

- `/mc cmd` 需要管理员权限，普通群员无法使用
- 命令执行结果超过 500 字时会自动截断
- MC→QQ 消息转发依赖服务器日志文件，需要正确配置 `log_path`
- 消息桥接仅在有群员绑定角色的群中生效
- 绑定数据存储在 `data/minecraft_rcon/mc_bindings.json`

## 兼容性

- 适用于所有支持 RCON 协议的 Minecraft 服务器（Fabric、Forge、Spigot、Paper 等）
- 支持 AstrBot v4.9.2 及以上版本
- 支持 aiocqhttp、QQ Official、QQ Official Webhook 平台

## Supports

- [AstrBot Repo](https://github.com/AstrBotDevs/AstrBot)
- [AstrBot 插件开发文档（中文）](https://docs.astrbot.app/dev/star/plugin-new.html)
- [AstrBot Plugin Development Docs (English)](https://docs.astrbot.app/en/dev/star/plugin-new.html)

## 许可证

AGPL-3.0