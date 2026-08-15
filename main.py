import asyncio
import os
import re
from typing import Any

from astrbot import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.event.filter import EventMessageType
from astrbot.api.message_components import Plain
from astrbot.api.star import Context, Star, register
from astrbot.core.star.star_tools import StarTools

from .bind_manager import BindManager
from .message_bridge import MessageBridge
from .rcon_client import RCONClient
from .whitelist_manager import WhitelistManager


@register(
    "astrbot_plugin_minecraft_rcon_for_fabric",
    "your_name",
    "Minecraft Fabric RCON 管理插件，支持 OP 命令执行、QQ-MC 消息互通、角色绑定",
    "1.0.0",
    "",
)
class MinecraftRCONPlugin(Star):
    """Minecraft Fabric RCON 管理插件

    通过 RCON 协议连接 Minecraft Fabric 服务器，提供：
    - OP 权限控制台命令执行
    - QQ 群 <-> MC 服务器消息互通
    - QQ 群员绑定游戏角色
    - 所有配置可通过 QQ 群指令管理
    """

    def __init__(self, context: Context, config: Any) -> None:
        super().__init__(context)
        self.config = config  # AstrBotConfig
        self._data_dir = str(StarTools.get_data_dir("minecraft_rcon"))

        # 配置项（从 AstrBot 配置读取，带默认值）
        self.rcon_host = self.config.get("rcon_host", "127.0.0.1")
        self.rcon_port = self.config.get("rcon_port", 25575)
        self.rcon_password = self.config.get("rcon_password", "")
        self.server_name = self.config.get("server_name", "MC Server")
        self.log_path = self.config.get("log_path", "")
        self.bridge_enabled = self.config.get("bridge_enabled", True)
        self.auto_forward = self.config.get("auto_forward", True)
        self.bridge_group_id = self.config.get("bridge_group_id", "")
        # 互通白名单，格式: group:群号,group:群号,user:QQ号（逗号分隔，可多个）
        self.bridge_whitelist = self.config.get("bridge_whitelist", "")
        # 创建白名单管理器（支持每个条目独立控制互通状态）
        self.whitelist_manager = WhitelistManager(self._data_dir)
        self.whitelist_manager.sync_from_config(self.bridge_whitelist)

        # 创建 RCON 客户端
        self.rcon = RCONClient(
            host=self.rcon_host,
            port=self.rcon_port,
            password=self.rcon_password,
        )
        # 创建绑定管理器
        self.bind_manager = BindManager(self._data_dir)
        # 创建消息桥
        self.bridge = MessageBridge(
            self.rcon,
            log_path=self.log_path,
            server_name=self.server_name,
        )
        # 设置桥接回调
        self.bridge.set_callbacks(
            on_mc_message=self._on_mc_message,
            on_player_join=self._on_player_join,
            on_player_leave=self._on_player_leave,
        )

        # 后台任务引用
        self._bridge_task: asyncio.Task | None = None
        self._connected = False

    async def _on_mc_message(self, player: str, message: str) -> None:
        """收到 MC 聊天消息回调

        Args:
            player: 玩家名
            message: 消息内容
        """
        target_groups = self._bridge_target_groups()
        if not target_groups:
            return
        try:
            # 查找该 MC 玩家绑定的 QQ 号（在任一目标群中查找）
            qq_id = None
            for gid in target_groups:
                qq_id = self.bind_manager.get_qq_by_mc_name(gid, player)
                if qq_id:
                    break
            display_name = f"{player}[{qq_id}]" if qq_id else player
            text = (
                f"⛏ [MC] {display_name}: {message}"
            )
            for gid in target_groups:
                await self.context.send_message(
                    gid,
                    [Plain(text)],
                )
        except Exception as e:
            logger.error(f"转发 MC 消息到 QQ 失败: {e}")

    async def _on_player_join(self, player: str) -> None:
        """玩家加入服务器回调

        Args:
            player: 玩家名
        """
        target_groups = self._bridge_target_groups()
        if not target_groups:
            return
        try:
            text = f"⛏ [MC] {player} 加入了游戏"
            for gid in target_groups:
                await self.context.send_message(
                    gid,
                    [Plain(text)],
                )
        except Exception as e:
            logger.error(f"发送玩家加入通知失败: {e}")

    async def _on_player_leave(self, player: str) -> None:
        """玩家离开服务器回调

        Args:
            player: 玩家名
        """
        target_groups = self._bridge_target_groups()
        if not target_groups:
            return
        try:
            text = f"⛏ [MC] {player} 离开了游戏"
            for gid in target_groups:
                await self.context.send_message(
                    gid,
                    [Plain(text)],
                )
        except Exception as e:
            logger.error(f"发送玩家离开通知失败: {e}")

    # ==================== 互通白名单 ====================

    def _is_whitelisted(self, group_id, qq_id) -> bool:
        """判断群和用户是否在互通白名单内且状态启用"""
        return self.whitelist_manager.is_whitelisted(group_id, qq_id)

    def _bridge_target_groups(self) -> list[str]:
        """获取 MC -> QQ 转发的目标群列表

        优先使用白名单中已启用的群；若白名单为空，回退到 bridge_group_id。
        """
        enabled = self.whitelist_manager.enabled_groups()
        if enabled:
            return enabled
        if self.bridge_group_id:
            return [self.bridge_group_id]
        return []

    # ==================== 消息桥接（QQ -> MC） ====================

    @filter.event_message_type(EventMessageType.GROUP_MESSAGE)
    async def on_group_message(self, event: AstrMessageEvent) -> None:
        """监听群消息，自动转发到 MC 服务器

        条件：
        - bridge_enabled = True
        - auto_forward = True
        - 发送者已绑定游戏角色
        - 消息不是 /mc 命令
        """
        if not self._check_bridge_ready(event):
            return

        message_str = event.message_str.strip()
        # 跳过命令消息
        if message_str.startswith("/"):
            return

        group_id = event.message_obj.group_id
        qq_id = event.get_sender_id()

        # 检查是否绑定了角色
        mc_name = self.bind_manager.get_mc_name(group_id, qq_id)
        if not mc_name:
            return

        # 转发到 MC
        await self._safe_send_to_mc(mc_name, message_str)

    def _check_bridge_ready(self, event: AstrMessageEvent) -> bool:
        """检查消息桥是否就绪

        Args:
            event: 消息事件

        Returns:
            bool: 是否就绪
        """
        if not self.bridge_enabled:
            return False
        if not self.auto_forward:
            return False
        if not self._connected:
            return False
        # 检查群/用户是否在互通白名单内
        group_id = event.message_obj.group_id
        qq_id = event.get_sender_id()
        if not self._is_whitelisted(group_id, qq_id):
            return False
        return True

    async def _safe_send_to_mc(
        self, player_name: str, message: str
    ) -> None:
        """安全发送消息到 MC（捕获异常）

        Args:
            player_name: 发送者名称
            message: 消息内容
        """
        try:
            await self.bridge.send_to_mc(player_name, message)
        except Exception as e:
            logger.error(f"发送消息到 MC 失败: {e}")

    # ==================== /mc 命令组 ====================

    @filter.command_group("mc")
    def mc(self):
        """Minecraft RCON 管理命令组"""
        pass

    @mc.command("bind")
    async def bind(self, event: AstrMessageEvent):
        """绑定 Minecraft 游戏角色\n
        用法: /mc bind <游戏ID>
        """
        # 从原始消息提取游戏ID
        raw_msg = event.message_str.strip()
        game_id = re.sub(r"^/?mc\s+bind\s*", "", raw_msg, flags=re.IGNORECASE).strip()

        qq_id = event.get_sender_id()
        group_id = event.message_obj.group_id

        if not game_id or len(game_id) > 16:
            yield event.plain_result(
                "游戏ID无效，长度应在 1-16 个字符之间"
            )
            return

        result = self.bind_manager.bind(group_id, qq_id, game_id)
        yield event.plain_result(f"✅ {result}")

    @mc.command("unbind")
    async def unbind(self, event: AstrMessageEvent):
        """解绑 Minecraft 游戏角色\n
        用法: /mc unbind
        """
        qq_id = event.get_sender_id()
        group_id = event.message_obj.group_id
        result = self.bind_manager.unbind(group_id, qq_id)
        yield event.plain_result(f"✅ {result}")

    @mc.command("info")
    async def info(self, event: AstrMessageEvent):
        """查看自己的绑定信息\n
        用法: /mc info
        """
        qq_id = event.get_sender_id()
        group_id = event.message_obj.group_id
        result = self.bind_manager.get_bind_info(group_id, qq_id)
        if "没有绑定" in result:
            yield event.plain_result(f"ℹ️ {result}")
        else:
            yield event.plain_result(f"ℹ️ {result}")

    @mc.command("say")
    async def say(self, event: AstrMessageEvent):
        """发送消息到 Minecraft 服务器\n
        用法: /mc say <消息>
        """
        if not self._connected:
            yield event.plain_result("❌ 未连接到 MC 服务器")
            return

        # 直接从原始消息提取完整内容
        raw_msg = event.message_str.strip()
        message = re.sub(r"^/?mc\s+say\s*", "", raw_msg, flags=re.IGNORECASE).strip()

        if not message:
            yield event.plain_result("❌ 请输入消息内容")
            return

        qq_id = event.get_sender_id()
        group_id = event.message_obj.group_id
        mc_name = self.bind_manager.get_mc_name(group_id, qq_id)

        display_name = mc_name or event.get_sender_name()
        await self._safe_send_to_mc(display_name, message)
        yield event.plain_result(f"✅ 消息已发送到 {self.server_name}")

    @mc.command("cmd")
    async def cmd(self, event: AstrMessageEvent):
        """以 OP 权限执行控制台命令（仅管理员）\n
        用法: /mc cmd <命令>
        """
        if not event.is_admin():
            yield event.plain_result("❌ 仅管理员可使用此命令")
            return

        # 直接从原始消息提取完整命令，绕过 AstrBot 参数解析限制
        # event.message_str 格式: "/mc cmd op Slate_xd"
        raw_msg = event.message_str.strip()
        # 去掉 /mc cmd 前缀，获取真正的命令部分
        command = re.sub(r"^/?mc\s+cmd\s*", "", raw_msg, flags=re.IGNORECASE).strip()

        if not command:
            yield event.plain_result("❌ 请输入要执行的命令，例如: /mc cmd op 玩家名")
            return

        # 去掉可能的前导 /，支持 /mc cmd /ban 和 /mc cmd ban 两种写法
        command = command.lstrip("/")

        if not self._connected:
            yield event.plain_result("❌ 未连接到 MC 服务器")
            return

        try:
            result = await self.rcon.send_command(command)
            if result:
                # 结果可能很长，截断显示
                max_len = 500
                if len(result) > max_len:
                    result = result[:max_len] + "..."
                yield event.plain_result(f"✅ 命令执行结果:\n{result}")
            else:
                yield event.plain_result("✅ 命令已执行（无返回结果）")
        except Exception as e:
            yield event.plain_result(f"❌ 命令执行失败: {e}")

    @mc.command("whitelist")
    async def whitelist(self, event: AstrMessageEvent):
        """管理互通白名单（仅管理员）\n
        用法:
          /mc whitelist list                      - 查看白名单状态
          /mc whitelist group <群号> <on|off>      - 启用/禁用群互通
          /mc whitelist user <QQ号> <on|off>       - 启用/禁用用户互通
          /mc whitelist rm group <群号>            - 移除群
          /mc whitelist rm user <QQ号>             - 移除用户
        """
        if not event.is_admin():
            yield event.plain_result("❌ 仅管理员可使用此命令")
            return

        raw_msg = event.message_str.strip()
        args = re.sub(r"^/?mc\s+whitelist\s*", "", raw_msg, flags=re.IGNORECASE).strip()
        parts = args.split()

        if not parts or parts[0].lower() == "list":
            yield event.plain_result(self.whitelist_manager.format_status())
            return

        action = parts[0].lower()

        # rm 子命令
        if action == "rm":
            if len(parts) < 3:
                yield event.plain_result("❌ 用法: /mc whitelist rm group <群号> 或 /mc whitelist rm user <QQ号>")
                return
            target = parts[1].lower()
            target_id = parts[2]
            if target == "group":
                yield event.plain_result(f"✅ {self.whitelist_manager.remove_group(target_id)}")
            elif target == "user":
                yield event.plain_result(f"✅ {self.whitelist_manager.remove_user(target_id)}")
            else:
                yield event.plain_result("❌ 目标类型必须是 group 或 user")
            return

        # 设置状态: group/user <id> <on|off>
        if action in ("group", "user"):
            if len(parts) < 3:
                yield event.plain_result(f"❌ 用法: /mc whitelist {action} <ID> <on|off>")
                return
            target_id = parts[1]
            state = parts[2].lower()
            if state not in ("on", "off", "true", "false", "1", "0", "启用", "禁用"):
                yield event.plain_result("❌ 状态必须是 on 或 off")
                return
            enabled = state in ("on", "true", "1", "启用")
            if action == "group":
                yield event.plain_result(f"✅ {self.whitelist_manager.set_group(target_id, enabled)}")
            else:
                yield event.plain_result(f"✅ {self.whitelist_manager.set_user(target_id, enabled)}")
            return

        yield event.plain_result(
            "❌ 未知操作。用法:\n"
            "  /mc whitelist list\n"
            "  /mc whitelist group <群号> <on|off>\n"
            "  /mc whitelist user <QQ号> <on|off>\n"
            "  /mc whitelist rm group <群号>\n"
            "  /mc whitelist rm user <QQ号>"
        )

    @mc.command("online")
    async def online(self, event: AstrMessageEvent):
        """查看在线玩家列表\n
        用法: /mc online
        """
        if not self._connected:
            yield event.plain_result("❌ 未连接到 MC 服务器")
            return

        try:
            result = await self.rcon.send_command("list")
            if result:
                yield event.plain_result(f"📋 在线玩家:\n{result}")
            else:
                yield event.plain_result("📋 无法获取在线玩家信息")
        except Exception as e:
            yield event.plain_result(f"❌ 获取在线列表失败: {e}")

    @mc.command("status")
    async def status(self, event: AstrMessageEvent):
        """查看服务器连接状态\n
        用法: /mc status
        """
        lines = [
            f"📊 {self.server_name} 状态",
            "━━━━━━━━━━━━━━━━",
            f"RCON 连接: {'✅ 已连接' if self._connected else '❌ 未连接'}",
            f"服务器地址: {self.rcon_host}:{self.rcon_port}",
            f"消息桥接: {'✅ 已启用' if self.bridge_enabled else '❌ 已禁用'}",
            f"自动转发: {'✅ 已开启' if self.auto_forward else '❌ 已关闭'}",
            f"日志监听: {'✅ 已启动' if self.log_path else '❌ 未配置'}",
            f"互通白名单: {len(self.whitelist_manager.groups)} 群 / {len(self.whitelist_manager.users)} 用户",
            f"绑定群组: {self.bridge_group_id or '未设置'}",
        ]
        yield event.plain_result("\n".join(lines))

    @mc.command("set")
    async def set_config(self, event: AstrMessageEvent):
        """设置插件配置项（仅管理员）\n
        用法: /mc set <配置项> <值>
        支持配置项: rcon_host, rcon_port, rcon_password, server_name,
                    log_path, bridge_enabled, auto_forward, bridge_group_id,
                    bridge_whitelist
        """
        if not event.is_admin():
            yield event.plain_result("❌ 仅管理员可使用此命令")
            return

        # 从原始消息提取参数
        raw_msg = event.message_str.strip()
        remaining = re.sub(r"^/?mc\s+set\s*", "", raw_msg, flags=re.IGNORECASE).strip()

        if not remaining:
            yield event.plain_result(
                "❌ 请输入配置项和值，例如: /mc set rcon_port 25575"
            )
            return

        # 拆分 key 和 value（key 是第一个词，后面都是 value）
        parts = remaining.split(maxsplit=1)
        key = parts[0].lower().strip()
        value = parts[1] if len(parts) > 1 else ""

        if not self._apply_config(key, value):
            yield event.plain_result(
                f"❌ 未知配置项: {key}\n"
                f"支持: rcon_host, rcon_port, rcon_password, server_name, "
                f"log_path, bridge_enabled, auto_forward, bridge_group_id, "
                f"bridge_whitelist"
            )
            return

        yield event.plain_result(f"✅ 已更新 {key} = {value}")

    def _apply_config(self, key: str, value: str) -> bool:
        """应用配置更新

        Args:
            key: 配置项名称
            value: 配置值

        Returns:
            bool: 是否成功
        """
        if key == "rcon_host":
            self.rcon_host = value
            self.rcon.host = value
        elif key == "rcon_port":
            try:
                self.rcon_port = int(value)
                self.rcon.port = self.rcon_port
            except ValueError:
                return False
        elif key == "rcon_password":
            self.rcon_password = value
            self.rcon.password = value
        elif key == "server_name":
            self.server_name = value
            self.bridge.server_name = value
        elif key == "log_path":
            self.log_path = value
            self.bridge.log_path = value
        elif key == "bridge_enabled":
            self.bridge_enabled = value.lower() in ("true", "1", "yes", "是")
        elif key == "auto_forward":
            self.auto_forward = value.lower() in ("true", "1", "yes", "是")
        elif key == "bridge_group_id":
            self.bridge_group_id = value
        elif key == "bridge_whitelist":
            self.bridge_whitelist = value
            self.whitelist_manager.sync_from_config(value)
        else:
            return False
        return True

    @mc.command("reload")
    async def reload(self, event: AstrMessageEvent):
        """重载 RCON 连接\n
        用法: /mc reload
        """
        if not event.is_admin():
            yield event.plain_result("❌ 仅管理员可使用此命令")
            return

        yield event.plain_result("🔄 正在重载 RCON 连接...")
        await self._disconnect_rcon()
        ok = await self._connect_rcon()
        if ok:
            yield event.plain_result("✅ RCON 连接已重载")
        else:
            yield event.plain_result("❌ RCON 连接失败，请检查配置")

    @mc.command("help")
    async def help(self, event: AstrMessageEvent):
        """显示帮助信息\n
        用法: /mc help
        """
        text = (
            "🎮 Minecraft RCON 插件帮助\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "【角色绑定】\n"
            "  /mc bind <游戏ID>  - 绑定游戏角色\n"
            "  /mc unbind          - 解绑角色\n"
            "  /mc info            - 查看绑定信息\n"
            "\n"
            "【消息互通】\n"
            "  /mc say <消息>      - 发送消息到 MC\n"
            "  绑定后直接在群聊发消息自动转发到 MC\n"
            "  /mc whitelist list  - 查看互通白名单\n"
            "  /mc whitelist group <群号> <on|off>  - 启用/禁用群互通\n"
            "  /mc whitelist user <QQ号> <on|off>   - 启用/禁用用户互通\n"
            "  /mc whitelist rm group/user <ID>     - 移除白名单条目\n"
            "\n"
            "【服务器管理】（仅管理员）\n"
            "  /mc cmd <命令>      - 执行控制台命令\n"
            "  /mc online          - 在线玩家列表\n"
            "  /mc status          - 服务器状态\n"
            "  /mc set <key> <val> - 修改配置\n"
            "  /mc reload          - 重载 RCON 连接\n"
            "\n"
            "【可配置项】\n"
            "  rcon_host, rcon_port, rcon_password,\n"
            "  server_name, log_path, bridge_enabled,\n"
            "  auto_forward, bridge_group_id,\n"
            "  bridge_whitelist（group:群号,user:QQ号）"
        )
        yield event.plain_result(text)

    # ==================== 生命周期管理 ====================

    async def _connect_rcon(self) -> bool:
        """连接 RCON 服务器

        Returns:
            bool: 是否连接成功
        """
        logger.info(
            f"正在连接 RCON 服务器 {self.rcon_host}:{self.rcon_port}..."
        )
        ok = await self.rcon.connect()
        self._connected = ok
        if ok:
            logger.info("RCON 连接成功")
            # 启动日志监听
            await self.bridge.start_log_watcher()
        else:
            logger.error("RCON 连接失败")
        return ok

    async def _disconnect_rcon(self) -> None:
        """断开 RCON 连接"""
        await self.bridge.stop_log_watcher()
        await self.rcon.close()
        self._connected = False

    async def _run_bridge_loop(self) -> None:
        """后台桥接循环：保持 RCON 连接"""
        while True:
            try:
                if not self._connected:
                    ok = await self._connect_rcon()
                    if not ok:
                        logger.warning(
                            "RCON 连接失败，将在 30 秒后重试"
                        )
                        await asyncio.sleep(30)
                        continue
                # 定期检查连接状态
                await asyncio.sleep(60)
                if self._connected and self.rcon.is_connected:
                    # 发送空命令保持连接活跃
                    await self.rcon.send_command(" ")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"桥接循环异常: {e}")
                self._connected = False
                await asyncio.sleep(10)

    async def initialize(self) -> None:
        """插件初始化（AstrBot 启动时调用）"""
        logger.info("Minecraft RCON 插件初始化中...")
        os.makedirs(self._data_dir, exist_ok=True)
        self._bridge_task = asyncio.create_task(self._run_bridge_loop())
        logger.info("Minecraft RCON 插件初始化完成")

    async def terminate(self) -> None:
        """插件卸载时清理"""
        logger.info("Minecraft RCON 插件正在关闭...")
        if self._bridge_task:
            self._bridge_task.cancel()
            try:
                await self._bridge_task
            except asyncio.CancelledError:
                pass
            self._bridge_task = None
        await self._disconnect_rcon()
        logger.info("Minecraft RCON 插件已关闭")
