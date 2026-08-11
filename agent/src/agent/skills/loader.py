"""SKILL.md 加载器 —— 解析 .agents/skills/ 目录中的标准 Skill 文件。

实现三层惰性加载架构：
  L1 - 元数据（name + description）
       → 会话初始化时加载，注入系统提示词 <available_skills> 区块
       → 每个技能约 100 token，开销极低，给模型提供「技能索引目录」
  L2 - 完整指令（SKILL.md 正文）
       → 模型推理判断任务匹配某技能 → 调用 use_skill 工具 → 惰性加载
       → 完整正文作为 tool_result 注入下一轮推理上下文
  L3 - 配套资源（scripts/、references/、assets/、examples/）
       → 技能执行过程中通过 read_file/run_shell 按需读取
       → 不进常驻上下文
       → use_skill 返回值自动列出可用 L3 资源

Skill 文件格式（与 Claude Code / Superpowers 标准 Skill 兼容）：
  ---
  name: skill-name
  description: one-line description
  ---
  # 正文指令...

设计理念：
  - 零依赖：仅需 PyYAML（项目中已有依赖）
  - 标准兼容：可直接使用从网上下载的 SKILL.md，无需修改格式
  - 优雅降级：skill 目录不存在或解析失败不抛异常，仅记录日志
  - 惰性优先：L1 元数据轻量常驻，L2 正文按需加载，不撑爆上下文窗口

使用方式：
    from src.agent.skills.loader import get_skill_loader

    loader = get_skill_loader()
    metas = loader.load_metas()         # L1: 元数据列表
    body = loader.load_body("brandkit") # L2: 完整正文（惰性）
    text = loader.get_available_skills_text()  # 系统提示词注入文本
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)


# =============================================================================
# 数据结构
# =============================================================================


@dataclass
class SkillMeta:
    """技能的轻量元数据（L1 层）。

    仅包含 name + description + 目录路径，约 100 token/skill。
    在会话初始化时全部注入系统提示词，模型据此判断是否匹配。

    Attributes:
        name: 技能唯一标识名（来自 SKILL.md frontmatter 的 name 字段）
        description: 技能描述（来自 frontmatter 的 description 字段）
        dir_path: SKILL.md 所在目录路径（用于后续 L2/L3 加载）
    """

    name: str
    description: str
    dir_path: Path


@dataclass
class SkillBody:
    """技能的完整内容（L2 层，惰性加载）。

    仅在模型调用 use_skill 工具后才加载，避免大量指令长期占用上下文。

    Attributes:
        name: 技能唯一标识名
        description: 技能描述
        body: SKILL.md 正文（去除 YAML frontmatter 后的完整 markdown）
        dir_path: SKILL.md 所在目录路径（用于 L3 资源加载）
    """

    name: str
    description: str
    body: str
    dir_path: Path


# =============================================================================
# SkillLoader —— SKILL.md 解析与缓存
# =============================================================================


class SkillLoader:
    """从 .agents/skills/ 目录加载标准 SKILL.md 文件。

    支持三层惰性加载：
      L1: load_metas() → 所有技能的 name + description（启动时调用）
      L2: load_body(name) → 单个技能的完整正文（use_skill 工具触发）
      L3: 配套资源通过现有的 read_file/run_shell 工具按需读取

    线程安全说明：
      当前实现非线程安全（使用简单 dict 缓存）。在 langgraph dev 的
      单线程 event loop 模型下安全。如将来引入多线程，需对 _metas
      和 _bodies 加锁。

    Attributes:
        skills_dir: SKILL.md 文件所在根目录
        _metas: L1 元数据缓存（首次 load_metas() 后填充）
        _bodies: L2 正文缓存（按需填充，避免重复读取磁盘）
    """

    def __init__(self, skills_dir: Optional[Path] = None):
        """初始化 SkillLoader。

        Args:
            skills_dir: Skill 目录路径。为 None 时从当前模块位置推导项目根目录，
                       然后在项目根下查找 .agents/skills/。
                       推导逻辑：loader.py → skills/ → agent/ → src/ → agent/（项目根）
        """
        if skills_dir is None:
            # 从模块位置推导项目根目录
            # loader.py 位于 src/agent/skills/，向上 4 级到达项目根 agent/
            project_root = Path(__file__).resolve().parent.parent.parent.parent
            skills_dir = project_root / ".agents" / "skills"
        self.skills_dir = Path(skills_dir)
        self._metas: Optional[list[SkillMeta]] = None
        self._bodies: dict[str, SkillBody] = {}

    # -------------------------------------------------------------------------
    # 内部工具方法
    # -------------------------------------------------------------------------

    @staticmethod
    def _parse_frontmatter(content: str) -> tuple[dict, str]:
        """解析 YAML frontmatter，返回 (元数据字典, 正文)。

        SKILL.md 文件格式：
          ---
          name: skill-name
          description: ...
          ---
          正文内容...

        若文件不以 --- 开头（无 frontmatter），则整个内容视为正文，
        元数据返回空字典。

        Args:
            content: SKILL.md 文件的完整文本内容。

        Returns:
            tuple[dict, str]: (frontmatter 字典, 去除 frontmatter 后的正文)
        """
        if not content.startswith("---"):
            return {}, content
        parts = content.split("---", 2)
        if len(parts) < 3:
            return {}, content
        try:
            meta = yaml.safe_load(parts[1]) or {}
        except yaml.YAMLError:
            meta = {}
        body = parts[2].strip()
        return meta, body

    def discover(self) -> list[Path]:
        """扫描 skills 目录，返回所有 SKILL.md 文件路径。

        扫描模式：<skills_dir>/*/SKILL.md
        即每个技能是 skills_dir 下的一个子目录，目录内包含 SKILL.md。

        Returns:
            list[Path]: 按名称排序的 SKILL.md 路径列表。目录不存在时返回空列表。
        """
        if not self.skills_dir.exists():
            logger.warning("Skills 目录不存在: %s", self.skills_dir)
            return []
        return sorted(self.skills_dir.glob("*/SKILL.md"))

    # -------------------------------------------------------------------------
    # L1 元数据加载（会话初始化时调用）
    # -------------------------------------------------------------------------

    def load_metas(self) -> list[SkillMeta]:
        """加载所有技能的 L1 元数据。

        扫描 .agents/skills/ 下每个子目录的 SKILL.md，
        仅解析 YAML frontmatter 中的 name 和 description。
        不加载正文内容。

        结果会被缓存——首次调用后，后续调用直接返回缓存。

        Returns:
            list[SkillMeta]: 所有已发现技能的元数据列表。
                            目录不存在或无有效 Skill 时返回空列表。
        """
        if self._metas is not None:
            return self._metas

        metas: list[SkillMeta] = []
        for md_path in self.discover():
            try:
                content = md_path.read_text(encoding="utf-8")
                frontmatter, _body_unused = self._parse_frontmatter(content)
                name = frontmatter.get("name", md_path.parent.name)
                description = frontmatter.get("description", "")
                metas.append(SkillMeta(
                    name=name,
                    description=description,
                    dir_path=md_path.parent,
                ))
            except Exception:
                logger.warning("解析 SKILL.md 失败: %s", md_path, exc_info=True)

        self._metas = metas
        logger.info("已加载 %d 个 Skill 元数据（L1）", len(metas))
        return metas

    # -------------------------------------------------------------------------
    # L2 正文惰性加载（use_skill 工具触发）
    # -------------------------------------------------------------------------

    def load_body(self, name: str) -> Optional[SkillBody]:
        """加载指定技能的 L2 完整正文。

        惰性加载——仅在模型调用 use_skill 工具时触发。
        读取 SKILL.md 全文（去除 frontmatter），缓存后返回。

        查找策略：
          1. 优先通过名称精确匹配元数据中的 name 字段
          2. 若无匹配元数据，尝试将 name 当作子目录名直接查找

        Args:
            name: 技能名称（如 "brandkit"、"design-taste-frontend"）

        Returns:
            SkillBody | None: 技能完整内容，找不到时返回 None
        """
        if name in self._bodies:
            return self._bodies[name]

        # 1. 通过元数据匹配查找目录
        metas = self.load_metas()
        meta = next((m for m in metas if m.name == name), None)
        if meta is not None:
            skill_dir = meta.dir_path
        else:
            # 2. 回退：直接用名称作为子目录名查找
            skill_dir = self.skills_dir / name

        md_path = skill_dir / "SKILL.md"
        if not md_path.exists():
            logger.warning("Skill 不存在: %s（查找路径: %s）", name, md_path)
            return None

        try:
            content = md_path.read_text(encoding="utf-8")
            frontmatter, body = self._parse_frontmatter(content)
            skill_body = SkillBody(
                name=frontmatter.get("name", name),
                description=frontmatter.get("description", ""),
                body=body,
                dir_path=skill_dir,
            )
            self._bodies[name] = skill_body
            logger.info("已加载 Skill 正文（L2）: %s（%d 字符）", name, len(body))
            return skill_body
        except Exception:
            logger.error("加载 Skill 正文失败: %s", name, exc_info=True)
            return None

    # -------------------------------------------------------------------------
    # 系统提示词生成
    # -------------------------------------------------------------------------

    def get_available_skills_text(self) -> str:
        """生成 <available_skills> 文本块，用于注入 Agent 系统提示词。

        包含所有可用技能的名称和描述。每个技能约 100 token。
        模型在首轮推理时可见此列表，自主判断任务是否匹配某技能。

        Returns:
            str: 格式化的可用技能文本块。无可用技能时返回空字符串。
        """
        metas = self.load_metas()
        if not metas:
            return ""

        lines = [
            "## 可用技能（Available Skills）",
            "",
            "你拥有以下预定义技能。当用户任务匹配某个技能的描述时，",
            "你必须先调用 `use_skill` 工具加载该技能的完整指令，",
            "然后再按照加载的指令执行任务。",
            "",
            "**技能列表：**",
            "",
        ]
        for m in metas:
            # 截断过长的描述以控制 token 开销
            desc = m.description
            if len(desc) > 150:
                desc = desc[:147] + "..."
            lines.append(f"- **{m.name}**: {desc}")
        lines.append("")
        return "\n".join(lines)

    def list_skill_names(self) -> list[str]:
        """返回所有可用技能的名称列表。

        Returns:
            list[str]: 技能名称列表，按字母排序。
        """
        return [m.name for m in self.load_metas()]

    # -------------------------------------------------------------------------
    # L3 配套资源发现（scripts/、references/、assets/、examples/）
    # -------------------------------------------------------------------------

    # L3 子目录名 → 工具映射（读取用 read_file，执行用 run_shell）
    _L3_DIRS: tuple[str, ...] = ("scripts", "references", "assets", "examples", "templates")
    _L3_CONTENT_DIRS: tuple[str, ...] = ("references", "assets", "examples", "templates")
    _L3_EXEC_DIRS: tuple[str, ...] = ("scripts",)

    def list_l3_resources(self, name: str) -> dict[str, list[str]]:
        """列出某技能的所有 L3 配套资源文件。

        扫描 <skill_dir>/ 下的 scripts/、references/、assets/、examples/ 子目录，
        返回按类别分组的文件名列表。

        约定：
          - scripts/    中的文件通过 run_shell 执行
          - references/ 中的文件通过 read_file 读取（规则文档、API 文档等）
          - assets/     中的文件通过 read_file 读取（模板、配置等）
          - examples/   中的文件通过 read_file 读取（示例输入输出）

        Args:
            name: 技能名称（如 "file-cleanup"、"brandkit"）

        Returns:
            dict[str, list[str]]: 类别 → 文件名列表。
                                  技能不存在或无 L3 资源时返回空字典。
        """
        body = self.load_body(name)
        if body is None:
            return {}

        resources: dict[str, list[str]] = {}
        for dirname in self._L3_DIRS:
            d = body.dir_path / dirname
            if d.is_dir():
                files = sorted([
                    p.name for p in d.iterdir() if p.is_file()
                ])
                if files:
                    resources[dirname] = files
        return resources

    def resolve_resource_path(
        self, name: str, category: str, filename: str
    ) -> Path | None:
        """解析 L3 资源的完整文件路径（含安全检查）。

        安全检查：确保解析后的路径仍在 skill 目录内，防止路径穿越攻击。

        Args:
            name: 技能名称
            category: 资源类别（"scripts" / "references" / "assets" / "examples"）
            filename: 文件名（不含路径，如 "scan_temp.py"）

        Returns:
            Path | None: 资源文件的绝对路径。skill 不存在、类别无效、
                         文件不存在或路径穿越时返回 None。
        """
        if category not in self._L3_DIRS:
            logger.warning("无效的 L3 资源类别: %s", category)
            return None

        body = self.load_body(name)
        if body is None:
            return None

        # 防止目录穿越：resolve 后必须仍在 skill 目录下
        skill_root = body.dir_path.resolve()
        target = (skill_root / category / filename).resolve()
        try:
            target.relative_to(skill_root)
        except ValueError:
            logger.warning("L3 资源路径穿越检测: %s", target)
            return None

        return target if target.is_file() else None

    def get_l3_resources_text(self, name: str) -> str:
        """生成 L3 资源清单的 Markdown 文本，用于注入 use_skill 返回值。

        按类别分组列出所有可用资源文件名，并标注使用方式：
          - scripts/ → run_shell
          - references/ / assets/ / examples/ → read_file

        Args:
            name: 技能名称

        Returns:
            str: 格式化的资源清单文本。无资源时返回空字符串。
        """
        resources = self.list_l3_resources(name)
        if not resources:
            return ""

        lines = ["## 配套资源（L3）", ""]
        for category in self._L3_DIRS:
            files = resources.get(category, [])
            if not files:
                continue
            usage = "run_shell" if category in self._L3_EXEC_DIRS else "read_file"
            lines.append(f"**{category}/**（通过 {usage} 使用）：")
            for f in files:
                lines.append(f"  - {f}")
            lines.append("")

        lines.append("需要使用上述资源时，请用对应的工具读取或执行。")
        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # 缓存管理
    # -------------------------------------------------------------------------

    def clear_cache(self) -> None:
        """清除所有缓存，强制下次访问重新从磁盘加载。

        用于热重载场景：用户添加/修改 SKILL.md 后无需重启 Agent。
        """
        self._metas = None
        self._bodies.clear()
        logger.info("Skill 缓存已清除")


# =============================================================================
# 全局单例
# =============================================================================

_skill_loader: Optional[SkillLoader] = None


def get_skill_loader(skills_dir: Optional[Path] = None) -> SkillLoader:
    """获取 SkillLoader 全局单例。

    首次调用时创建实例并扫描 .agents/skills/ 目录。
    后续调用返回同一实例（利用缓存避免重复磁盘 I/O）。

    Args:
        skills_dir: 可选，自定义 skills 目录路径。仅首次调用时生效。

    Returns:
        SkillLoader: 全局单例实例。
    """
    global _skill_loader
    if _skill_loader is None:
        _skill_loader = SkillLoader(skills_dir=skills_dir)
    return _skill_loader


def reload_skills() -> bool:
    """热重载所有 Skill：清除缓存 → 重新扫描 → 重新加载元数据。

    用于 use_skill 工具中新增的 reload 能力，
    以及 reload_mcp_tools 热重载时同步刷新。

    Returns:
        bool: 重载后是否有可用技能。
    """
    loader = get_skill_loader()
    loader.clear_cache()
    metas = loader.load_metas()
    return len(metas) > 0
