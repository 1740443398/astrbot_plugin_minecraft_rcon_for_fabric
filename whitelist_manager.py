import json
import os

from astrbot import logger


class WhitelistManager:
    """互通白名单管理器

    支持多个群 / 用户白名单，且每个条目可单独控制互通状态（on/off）。
    白名单数据存储为 JSON 文件，持久化到 data 目录。

    数据格式:
    {
        "groups": {"123456": true, "789012": false},
        "users": {"10001": true, "10002": false}
    }
    """

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        self.whitelist_file = os.path.join(data_dir, "mc_whitelist.json")
        self.groups: dict[str, bool] = {}  # {group_id: enabled}
        self.users: dict[str, bool] = {}  # {qq_id: enabled}
        self._load()

    def _load(self) -> None:
        """从文件加载白名单数据"""
        try:
            if os.path.exists(self.whitelist_file):
                with open(self.whitelist_file, encoding="utf-8") as f:
                    data = json.load(f)
                self.groups = dict(data.get("groups", {}))
                self.users = dict(data.get("users", {}))
                logger.info(
                    f"加载互通白名单: {len(self.groups)} 个群, "
                    f"{len(self.users)} 个用户"
                )
        except Exception as e:
            logger.error(f"加载白名单数据失败: {e}")
            self.groups = {}
            self.users = {}

    def _save(self) -> None:
        """保存白名单数据到文件"""
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(self.whitelist_file, "w", encoding="utf-8") as f:
                json.dump(
                    {"groups": self.groups, "users": self.users},
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception as e:
            logger.error(f"保存白名单数据失败: {e}")

    def sync_from_config(self, raw: str) -> None:
        """从配置字符串同步初始白名单

        格式: group:群号,group:群号,user:QQ号（逗号分隔）。
        新条目默认启用；已存在的条目保留其原有状态。

        Args:
            raw: 配置字符串
        """
        for item in str(raw or "").split(","):
            item = item.strip()
            if not item:
                continue
            if item.lower().startswith("group:"):
                gid = item.split(":", 1)[1].strip()
                if gid and gid not in self.groups:
                    self.groups[gid] = True
            elif item.lower().startswith("user:"):
                uid = item.split(":", 1)[1].strip()
                if uid and uid not in self.users:
                    self.users[uid] = True

    def set_group(self, group_id: str, enabled: bool) -> str:
        """设置群白名单互通状态

        Args:
            group_id: 群号
            enabled: 是否启用

        Returns:
            str: 提示消息
        """
        self.groups[group_id] = enabled
        self._save()
        return f"已{'启用' if enabled else '禁用'}群 {group_id} 的消息互通"

    def set_user(self, qq_id: str, enabled: bool) -> str:
        """设置用户白名单互通状态

        Args:
            qq_id: QQ 号
            enabled: 是否启用

        Returns:
            str: 提示消息
        """
        self.users[qq_id] = enabled
        self._save()
        return f"已{'启用' if enabled else '禁用'}用户 {qq_id} 的消息互通"

    def remove_group(self, group_id: str) -> str:
        """从白名单移除群

        Args:
            group_id: 群号

        Returns:
            str: 提示消息
        """
        if group_id in self.groups:
            del self.groups[group_id]
            self._save()
            return f"已从白名单移除群 {group_id}"
        return f"群 {group_id} 不在白名单中"

    def remove_user(self, qq_id: str) -> str:
        """从白名单移除用户

        Args:
            qq_id: QQ 号

        Returns:
            str: 提示消息
        """
        if qq_id in self.users:
            del self.users[qq_id]
            self._save()
            return f"已从白名单移除用户 {qq_id}"
        return f"用户 {qq_id} 不在白名单中"

    def is_whitelisted(self, group_id, qq_id) -> bool:
        """判断群和用户是否在互通白名单内且状态启用

        规则：
        - 有群白名单时，群必须在白名单中且状态为启用
        - 有用户白名单时，用户必须在白名单中且状态为启用
        """
        gid = str(group_id)
        uid = str(qq_id)
        if self.groups:
            if gid not in self.groups:
                return False
            if not self.groups[gid]:
                return False
        if self.users:
            if uid not in self.users:
                return False
            if not self.users[uid]:
                return False
        return True

    def enabled_groups(self) -> list[str]:
        """获取所有互通启用的群 ID 列表"""
        return sorted(gid for gid, en in self.groups.items() if en)

    def format_status(self) -> str:
        """生成白名单状态文本"""
        lines = ["📋 互通白名单状态"]
        lines.append("━━━━━━━━━━━━━━━━")
        if not self.groups and not self.users:
            lines.append("（未配置白名单，所有群/用户均可互通）")
        if self.groups:
            lines.append("【群】")
            for gid, en in sorted(self.groups.items()):
                lines.append(f"  {gid}  {'✅ 启用' if en else '❌ 禁用'}")
        if self.users:
            lines.append("【用户】")
            for uid, en in sorted(self.users.items()):
                lines.append(f"  {uid}  {'✅ 启用' if en else '❌ 禁用'}")
        return "\n".join(lines)
