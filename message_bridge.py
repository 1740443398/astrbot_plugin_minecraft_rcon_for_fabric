import asyncio
import json
import os
import re
from time import time
from typing import Any

from astrbot import logger

from .rcon_client import RCONClient


class MessageBridge:
    """QQ-MC 消息桥接器

    负责在 QQ 群和 Minecraft 服务器之间双向转发消息。
    - QQ -> MC: 通过 RCON 执行 /tellraw 命令
    - MC -> QQ: 通过监听服务器日志文件获取聊天消息
    """

    # 匹配 Minecraft 聊天消息的正则
    # 格式: [时间] [线程/信息]: <玩家> 消息内容
    _CHAT_PATTERN = re.compile(
        r"<(\w+)>\s(.+)"  # <player> message
    )
    # 匹配带时间戳的日志行
    _LOG_LINE_PATTERN = re.compile(
        r"\[.+?\]\s\[.+?/(?:INFO|CHAT)\]:\s(.+)"
    )
    # 服务器启动/停止/玩家加入离开消息
    _JOIN_PATTERN = re.compile(r"(\w+) joined the game")
    _LEAVE_PATTERN = re.compile(r"(\w+) left the game")

    def __init__(
        self,
        rcon_client: RCONClient,
        log_path: str = "",
        server_name: str = "MC Server",
    ) -> None:
        self.rcon = rcon_client
        self.log_path = log_path
        self.server_name = server_name
        self._running = False
        self._log_task: asyncio.Task | None = None
        self._on_mc_message: Any = None  # 回调: async (player, message) -> None
        self._on_player_join: Any = None  # 回调: async (player) -> None
        self._on_player_leave: Any = None  # 回调: async (player) -> None
        self._last_position: int = 0
        # 用于 MC -> QQ 消息的去重（时间窗口：5 分钟内相同消息不重复推送）
        self._last_messages: dict[str, float] = {}
        self._dedup_window = 300  # 5 分钟

    def set_callbacks(
        self,
        on_mc_message: Any = None,
        on_player_join: Any = None,
        on_player_leave: Any = None,
    ) -> None:
        """设置消息回调

        Args:
            on_mc_message: MC 聊天消息回调 async (player, message) -> None
            on_player_join: 玩家加入回调 async (player) -> None
            on_player_leave: 玩家离开回调 async (player) -> None
        """
        self._on_mc_message = on_mc_message
        self._on_player_join = on_player_join
        self._on_player_leave = on_player_leave

    async def send_to_mc(
        self, player_name: str, message: str, platform: str = "QQ"
    ) -> bool:
        """发送消息到 Minecraft 服务器

        Args:
            player_name: 发送者名称
            message: 消息内容
            platform: 平台名称

        Returns:
            bool: 是否发送成功
        """
        # 转义 JSON 字符串中的特殊字符
        safe_name = json.dumps(player_name, ensure_ascii=False)[1:-1]
        safe_msg = json.dumps(message, ensure_ascii=False)[1:-1]

        tellraw_cmd = (
            f'tellraw @a '
            f'[{{"text":"[{platform}] ","color":"green"}},'
            f'{{"text":"{safe_name}","color":"yellow"}},'
            f'{{"text":": ","color":"white"}},'
            f'{{"text":"{safe_msg}","color":"white"}}]'
        )
        result = await self.rcon.send_command(tellraw_cmd)
        return result is not None

    async def send_server_message(self, message: str) -> bool:
        """发送服务器公告消息到 MC

        Args:
            message: 公告内容

        Returns:
            bool: 是否发送成功
        """
        safe_msg = json.dumps(message, ensure_ascii=False)[1:-1]
        cmd = (
            f'tellraw @a '
            f'[{{"text":"[公告] ","color":"gold"}},'
            f'{{"text":"{safe_msg}","color":"white"}}]'
        )
        result = await self.rcon.send_command(cmd)
        return result is not None

    async def start_log_watcher(self) -> None:
        """启动日志文件监听任务"""
        if not self.log_path or not os.path.exists(self.log_path):
            logger.warning(
                f"MC 服务器日志文件不存在: {self.log_path}，"
                f"MC->QQ 消息转发将不可用"
            )
            return

        # 先停止旧的任务，避免重复监听
        await self.stop_log_watcher()

        self._running = True
        self._log_task = asyncio.create_task(self._watch_log())
        logger.info(f"日志监听已启动: {self.log_path}")

    async def stop_log_watcher(self) -> None:
        """停止日志文件监听"""
        self._running = False
        if self._log_task:
            self._log_task.cancel()
            try:
                await self._log_task
            except asyncio.CancelledError:
                pass
            self._log_task = None
        logger.info("日志监听已停止")

    async def _watch_log(self) -> None:
        """监听日志文件主循环"""
        # 记录初始位置
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                f.seek(0, os.SEEK_END)
                self._last_position = f.tell()
        except OSError as e:
            logger.error(f"读取日志文件失败: {e}")
            return

        while self._running:
            try:
                await self._check_log_file()
                await asyncio.sleep(1)  # 每秒检查一次
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"日志监听异常: {e}")
                await asyncio.sleep(5)

    async def _check_log_file(self) -> None:
        """检查日志文件是否有新内容"""
        try:
            if not os.path.exists(self.log_path):
                return

            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                # 如果文件被截断或重置，重新从开头读取
                file_size = os.path.getsize(self.log_path)
                if file_size < self._last_position:
                    self._last_position = 0

                f.seek(self._last_position)
                new_lines = f.readlines()
                self._last_position = f.tell()

            for line in new_lines:
                line = line.rstrip("\n\r")
                await self._process_log_line(line)

        except OSError as e:
            logger.debug(f"读取日志文件失败: {e}")

    async def _process_log_line(self, line: str) -> None:
        """处理单行日志

        Args:
            line: 日志行
        """
        # 提取日志内容（去掉时间戳前缀）
        content = self._extract_log_content(line)
        if not content:
            return

        # 检查玩家加入/离开
        join_match = self._JOIN_PATTERN.match(content)
        if join_match and self._on_player_join:
            player = join_match.group(1)
            if not self._is_duplicate(f"join:{player}"):
                await self._on_player_join(player)
            return

        leave_match = self._LEAVE_PATTERN.match(content)
        if leave_match and self._on_player_leave:
            player = leave_match.group(1)
            if not self._is_duplicate(f"leave:{player}"):
                await self._on_player_leave(player)
            return

        # 检查聊天消息
        chat_match = self._CHAT_PATTERN.match(content)
        if chat_match and self._on_mc_message:
            player = chat_match.group(1)
            message = chat_match.group(2)
            dedup_key = f"chat:{player}:{message}"
            if not self._is_duplicate(dedup_key):
                await self._on_mc_message(player, message)

    @staticmethod
    def _extract_log_content(line: str) -> str | None:
        """从日志行中提取实际内容（去掉时间戳等前缀）

        Args:
            line: 原始日志行

        Returns:
            str | None: 提取的内容
        """
        match = MessageBridge._LOG_LINE_PATTERN.match(line)
        if match:
            return match.group(1)
        return line if line.strip() else None

    def _is_duplicate(self, key: str) -> bool:
        """检查消息是否重复（时间窗口去重）

        在 _dedup_window 秒内，相同的 key 不会重复推送。
        同时自动清理过期记录，防止内存泄漏。

        Args:
            key: 消息去重键

        Returns:
            bool: 是否已存在
        """
        now = time()
        # 清理过期的记录
        expired = [k for k, t in self._last_messages.items() if now - t > self._dedup_window]
        for k in expired:
            del self._last_messages[k]
        # 检查是否重复
        if key in self._last_messages:
            return True
        self._last_messages[key] = now
        return False
