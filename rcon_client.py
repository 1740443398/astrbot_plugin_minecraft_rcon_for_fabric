import asyncio
import struct
from typing import Any

from astrbot import logger


class RCONClient:
    """异步 Minecraft RCON 客户端

    实现 Minecraft RCON 协议（Server Query Request Protocol），
    用于通过 TCP 远程执行 Minecraft 服务器控制台命令。
    """

    # RCON 协议包类型
    SERVERDATA_AUTH = 3
    SERVERDATA_AUTH_RESPONSE = 2
    SERVERDATA_EXECCOMMAND = 2
    SERVERDATA_RESPONSE_VALUE = 0

    def __init__(
        self, host: str = "127.0.0.1", port: int = 25575, password: str = ""
    ) -> None:
        self.host = host
        self.port = port
        self.password = password
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._request_id: int = 0
        self._authenticated: bool = False
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> bool:
        """连接到 RCON 服务器并进行身份验证

        Returns:
            bool: 是否成功连接并验证
        """
        # 先清理上次残留的连接，避免资源泄漏
        await self.close()

        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout=5
            )
            self._request_id = 0
            # 认证过程也要有超时保护
            auth_ok = await asyncio.wait_for(
                self._authenticate(), timeout=5
            )
            if not auth_ok:
                await self.close()
            return auth_ok
        except asyncio.TimeoutError:
            logger.error(f"RCON 连接超时: {self.host}:{self.port}")
            await self.close()
            return False
        except OSError as e:
            logger.error(f"RCON 连接失败: {e}")
            await self.close()
            return False
        except Exception as e:
            logger.error(f"RCON 连接异常: {e}")
            await self.close()
            return False

    async def _authenticate(self) -> bool:
        """发送认证包

        Returns:
            bool: 是否认证成功
        """
        self._request_id += 1
        pid = self._request_id
        packet = self._create_packet(pid, self.SERVERDATA_AUTH, self.password)
        try:
            await self._send_packet(packet)
            response = await self._receive_packet(self._reader)
            if response and response.get("request_id") == pid:
                self._authenticated = True
                return True
            logger.error("RCON 认证失败：密码错误")
            return False
        except Exception as e:
            logger.error(f"RCON 认证异常: {e}")
            return False

    async def send_command(self, command: str) -> str:
        """发送命令到 Minecraft 服务器

        Args:
            command: 要执行的命令（如 "list", "say hello"）

        Returns:
            str: 命令执行结果
        """
        if not self.is_connected:
            if not await self.connect():
                return ""

        async with self._lock:
            self._request_id += 1
            pid = self._request_id
            packet = self._create_packet(pid, self.SERVERDATA_EXECCOMMAND, command)
            try:
                await self._send_packet(packet)
                return await self._read_all_responses(self._reader, pid)
            except Exception as e:
                logger.error(f"RCON 命令执行失败 [{command}]: {e}")
                return ""

    async def _read_all_responses(
        self, reader: asyncio.StreamReader, expected_pid: int
    ) -> str:
        """读取所有响应包直到收到结束包

        RCON 协议可能返回多个包，需要收集所有响应。
        """
        result_parts: list[str] = []
        try:
            while True:
                response = await asyncio.wait_for(
                    self._receive_packet(reader), timeout=3
                )
                if response is None:
                    break
                rid = response.get("request_id", -1)
                body = response.get("body", "")
                if rid == expected_pid and body:
                    result_parts.append(body.rstrip("\n"))
                if rid == expected_pid:
                    # 收到预期的响应后，继续检查是否有更多数据
                    continue
                # 其他包忽略
        except asyncio.TimeoutError:
            pass  # 超时说明数据接收完毕
        return "\n".join(result_parts)

    async def close(self) -> None:
        """关闭 RCON 连接"""
        self._authenticated = False
        if self._writer and not self._writer.is_closing():
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._writer = None
        self._reader = None

    @staticmethod
    def _create_packet(
        request_id: int, ptype: int, body: str
    ) -> bytes:
        """创建 RCON 协议包

        格式: [长度(4字节)][请求ID(4字节)][类型(4字节)][正文(以null结尾)][空填充(2字节)]
        """
        payload = body.encode("utf-8") + b"\x00\x00"
        length = 4 + 4 + len(payload)  # ID + 类型 + payload
        return struct.pack("<ii", length, request_id) + struct.pack(
            "<i", ptype
        ) + payload

    async def _send_packet(self, packet: bytes) -> None:
        """发送 RCON 包并确保数据被刷新到网络"""
        self._writer.write(packet)
        await self._writer.drain()

    @staticmethod
    async def _receive_packet(
        reader: asyncio.StreamReader,
    ) -> dict[str, Any] | None:
        """接收一个 RCON 包"""
        try:
            header = await reader.readexactly(4)
            length = struct.unpack("<i", header)[0]
            if length <= 0 or length > 4096:
                return None
            body = await reader.readexactly(length)
            request_id = struct.unpack("<i", body[:4])[0]
            ptype = struct.unpack("<i", body[4:8])[0]
            payload = body[8:-2].decode("utf-8", errors="replace")
            return {"request_id": request_id, "type": ptype, "body": payload}
        except asyncio.IncompleteReadError:
            return None
        except Exception as e:
            logger.debug(f"RCON 接收包异常: {e}")
            return None
