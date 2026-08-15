import json
import os

from astrbot import logger


class BindManager:
    """玩家绑定管理器

    管理 QQ 用户与 Minecraft 游戏角色的绑定关系。
    绑定数据存储为 JSON 文件，按群组隔离。
    """

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        self.bind_file = os.path.join(data_dir, "mc_bindings.json")
        self._bindings: dict[str, dict[str, str]] = {}  # {group_id: {qq_id: mc_name}}
        self._load()

    def _load(self) -> None:
        """从文件加载绑定数据"""
        try:
            if os.path.exists(self.bind_file):
                with open(self.bind_file, encoding="utf-8") as f:
                    data = json.load(f)
                self._bindings = data if isinstance(data, dict) else {}
                count = sum(len(v) for v in self._bindings.values())
                logger.info(f"加载玩家绑定数据: {count} 条记录")
        except Exception as e:
            logger.error(f"加载绑定数据失败: {e}")
            self._bindings = {}

    def _save(self) -> None:
        """保存绑定数据到文件"""
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(self.bind_file, "w", encoding="utf-8") as f:
                json.dump(self._bindings, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存绑定数据失败: {e}")

    def bind(self, group_id: str, qq_id: str, mc_name: str) -> str:
        """绑定 QQ 用户到 Minecraft 角色

        Args:
            group_id: 群号
            qq_id: QQ 号
            mc_name: Minecraft 游戏名

        Returns:
            str: 提示消息
        """
        if group_id not in self._bindings:
            self._bindings[group_id] = {}

        old_bind = self._bindings[group_id].get(qq_id)
        self._bindings[group_id][qq_id] = mc_name
        self._save()

        if old_bind:
            return f"已将绑定从 {old_bind} 更新为 {mc_name}"
        return f"绑定成功！{mc_name}"

    def unbind(self, group_id: str, qq_id: str) -> str:
        """解绑 QQ 用户

        Args:
            group_id: 群号
            qq_id: QQ 号

        Returns:
            str: 提示消息
        """
        if (
            group_id not in self._bindings
            or qq_id not in self._bindings[group_id]
        ):
            return "你还未绑定任何游戏角色"

        mc_name = self._bindings[group_id].pop(qq_id)
        if not self._bindings[group_id]:
            del self._bindings[group_id]
        self._save()
        return f"已解绑 {mc_name}"

    def get_mc_name(self, group_id: str, qq_id: str) -> str | None:
        """获取QQ号绑定的MC角色名

        Args:
            group_id: 群号
            qq_id: QQ 号

        Returns:
            str | None: Minecraft 角色名，未绑定返回 None
        """
        return self._bindings.get(group_id, {}).get(qq_id)

    def get_qq_by_mc_name(self, group_id: str, mc_name: str) -> str | None:
        """通过MC角色名查找QQ号

        Args:
            group_id: 群号
            mc_name: Minecraft 角色名

        Returns:
            str | None: QQ 号，未找到返回 None
        """
        for qq_id, name in self._bindings.get(group_id, {}).items():
            if name.lower() == mc_name.lower():
                return qq_id
        return None

    def get_group_bindings(self, group_id: str) -> dict[str, str]:
        """获取指定群的所有绑定

        Args:
            group_id: 群号

        Returns:
            dict: {qq_id: mc_name}
        """
        return dict(self._bindings.get(group_id, {}))

    def get_bind_info(self, group_id: str, qq_id: str) -> str:
        """获取绑定信息文本

        Args:
            group_id: 群号
            qq_id: QQ 号

        Returns:
            str: 绑定信息
        """
        mc_name = self.get_mc_name(group_id, qq_id)
        if mc_name:
            return f"你的游戏角色: {mc_name}"
        return "你还没有绑定游戏角色，使用 /mc bind <游戏ID> 进行绑定"

    def unbind_by_mc_name(self, group_id: str, mc_name: str) -> str | None:
        """通过MC角色名解绑

        Args:
            group_id: 群号
            mc_name: Minecraft 角色名

        Returns:
            str | None: 被解绑的 QQ 号，未找到返回 None
        """
        qq_id = self.get_qq_by_mc_name(group_id, mc_name)
        if qq_id:
            self.unbind(group_id, qq_id)
            return qq_id
        return None

    def get_all_bindings(self) -> dict[str, dict[str, str]]:
        """获取所有绑定数据

        Returns:
            dict: {group_id: {qq_id: mc_name}}
        """
        return dict(self._bindings)
