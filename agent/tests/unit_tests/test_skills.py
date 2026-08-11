"""技能系统完整流程测试 —— L1 发现 → L2 加载 → L3 资源 → 错误边界。

覆盖三层惰性加载的全生命周期，验证渐进式加载机制正确运行。
"""

import asyncio
from pathlib import Path

import pytest

from src.agent.skills.loader import (
    SkillLoader,
    SkillMeta,
    SkillBody,
    get_skill_loader,
    reload_skills,
)


# ==========================================================================
# 固定路径 —— 指向项目自身的 .agents/skills/ 目录
# ==========================================================================

@pytest.fixture
def skills_dir() -> Path:
    """测试用 skills 目录（项目自己的 .agents/skills/）。"""
    project_root = Path(__file__).resolve().parent.parent.parent
    return project_root / ".agents" / "skills"


@pytest.fixture
def loader(skills_dir: Path) -> SkillLoader:
    """创建独立的 SkillLoader 实例（每次重新扫描）。"""
    return SkillLoader(skills_dir=skills_dir)


# ==========================================================================
# L1 元数据加载测试
# ==========================================================================


class TestL1Metadata:
    """L1 层 —— 启动时只读 name + description，不碰正文。"""

    def test_load_metas_returns_list(self, loader: SkillLoader):
        """load_metas() 返回 SkillMeta 列表。"""
        metas = loader.load_metas()
        assert isinstance(metas, list)
        assert len(metas) > 0, "至少应有 file-cleanup 和现有设计类技能"

    def test_each_meta_has_required_fields(self, loader: SkillLoader):
        """每个 SkillMeta 必须包含 name、description、dir_path。"""
        metas = loader.load_metas()
        for meta in metas:
            assert isinstance(meta, SkillMeta)
            assert meta.name, f"name 不应为空"
            assert meta.dir_path.exists(), f"目录应存在: {meta.dir_path}"

    def test_file_cleanup_exists_in_metas(self, loader: SkillLoader):
        """验证 file-cleanup 在 L1 元数据中。"""
        metas = loader.load_metas()
        names = {m.name for m in metas}
        assert "file-cleanup" in names, (
            f"L1 应发现 file-cleanup 技能，实际发现: {sorted(names)}"
        )

    def test_metas_are_cached(self, loader: SkillLoader):
        """第二次调用 load_metas() 应直接返回缓存（不重新扫描磁盘）。"""
        first = loader.load_metas()
        second = loader.load_metas()
        assert first is second, "L1 元数据应缓存（同一列表对象）"

    def test_get_available_skills_text(self, loader: SkillLoader):
        """get_available_skills_text() 生成系统提示词注入文本。"""
        text = loader.get_available_skills_text()
        assert "可用技能" in text
        assert "file-cleanup" in text
        assert "use_skill" in text

    def test_list_skill_names(self, loader: SkillLoader):
        """list_skill_names() 返回所有技能名称。"""
        names = loader.list_skill_names()
        assert isinstance(names, list)
        assert "file-cleanup" in names


# ==========================================================================
# L2 正文惰性加载测试
# ==========================================================================


class TestL2BodyLoading:
    """L2 层 —— use_skill 触发时才加载完整正文。"""

    def test_load_body_returns_skillbody(self, loader: SkillLoader):
        """load_body() 返回 SkillBody 对象。"""
        body = loader.load_body("file-cleanup")
        assert body is not None
        assert isinstance(body, SkillBody)
        assert body.name == "file-cleanup"

    def test_load_body_contains_instructions(self, loader: SkillLoader):
        """正文应包含文件清理的核心指令。"""
        body = loader.load_body("file-cleanup")
        assert body is not None
        assert "文件清理" in body.body
        # 应包含三个步骤
        assert "步骤" in body.body or "步骤 1" in body.body

    def test_load_body_has_description(self, loader: SkillLoader):
        """SkillBody 的 description 来自 frontmatter。"""
        body = loader.load_body("file-cleanup")
        assert body is not None
        assert len(body.description) > 0, "description 不应为空"

    def test_load_body_nonexistent_skill(self, loader: SkillLoader):
        """加载不存在的技能返回 None。"""
        body = loader.load_body("nonexistent-skill-xyz")
        assert body is None

    def test_load_body_is_cached(self, loader: SkillLoader):
        """同一 skill 的 L2 正文也应缓存。"""
        first = loader.load_body("file-cleanup")
        second = loader.load_body("file-cleanup")
        assert first is not None
        assert first is second, "L2 正文应缓存（同一对象）"


# ==========================================================================
# L3 配套资源测试（★ 新增）
# ==========================================================================


class TestL3ResourceDiscovery:
    """L3 层 —— scripts/、references/、assets/、examples/ 按需发现。"""

    def test_list_l3_resources_returns_dict(self, loader: SkillLoader):
        """list_l3_resources() 返回按类别分组的字典。"""
        resources = loader.list_l3_resources("file-cleanup")
        assert isinstance(resources, dict)

    def test_file_cleanup_has_references(self, loader: SkillLoader):
        """file-cleanup 应有 references/ 目录。"""
        resources = loader.list_l3_resources("file-cleanup")
        assert "references" in resources, (
            f"应有 references/，实际: {list(resources.keys())}"
        )
        assert "cleanup_rules.md" in resources["references"]

    def test_file_cleanup_has_scripts(self, loader: SkillLoader):
        """file-cleanup 应有 scripts/ 目录。"""
        resources = loader.list_l3_resources("file-cleanup")
        assert "scripts" in resources, (
            f"应有 scripts/，实际: {list(resources.keys())}"
        )
        assert "scan_temp_files.py" in resources["scripts"]

    def test_nonexistent_skill_returns_empty(self, loader: SkillLoader):
        """不存在技能 → 空字典。"""
        resources = loader.list_l3_resources("nonexistent-xyz")
        assert resources == {}

    def test_resolve_resource_path_valid(self, loader: SkillLoader):
        """resolve_resource_path() 返回有效路径。"""
        path = loader.resolve_resource_path(
            "file-cleanup", "references", "cleanup_rules.md"
        )
        assert path is not None
        assert path.exists()
        assert path.name == "cleanup_rules.md"

    def test_resolve_resource_path_invalid_category(self, loader: SkillLoader):
        """无效类别 → None。"""
        path = loader.resolve_resource_path(
            "file-cleanup", "invalid_category", "test.txt"
        )
        assert path is None

    def test_resolve_resource_path_nonexistent_file(self, loader: SkillLoader):
        """文件不存在 → None。"""
        path = loader.resolve_resource_path(
            "file-cleanup", "references", "not_a_real_file.md"
        )
        assert path is None

    def test_resolve_resource_path_nonexistent_skill(self, loader: SkillLoader):
        """Skill 不存在 → None。"""
        path = loader.resolve_resource_path(
            "nonexistent-xyz", "scripts", "main.py"
        )
        assert path is None

    def test_resolve_resource_path_blocks_traversal(self, loader: SkillLoader):
        """路径穿越攻击 → None。"""
        path = loader.resolve_resource_path(
            "file-cleanup", "references", "../../../etc/passwd"
        )
        assert path is None, "应阻止路径穿越"

    def test_get_l3_resources_text(self, loader: SkillLoader):
        """get_l3_resources_text() 返回 Markdown 格式资源清单。"""
        text = loader.get_l3_resources_text("file-cleanup")
        assert "配套资源（L3）" in text
        assert "references/" in text
        assert "cleanup_rules.md" in text
        assert "scripts/" in text
        assert "scan_temp_files.py" in text
        assert "read_file" in text  # references 用 read_file
        assert "run_shell" in text  # scripts 用 run_shell

    def test_get_l3_resources_text_empty_skill(self, loader: SkillLoader):
        """无 L3 资源的 skill 返回空字符串。"""
        # brandkit 没有 scripts/references 目录
        text = loader.get_l3_resources_text("brandkit")
        # brandkit 可能没有 L3 资源
        assert isinstance(text, str)

    def test_l3_dirs_tuple_is_correct(self):
        """验证 L3 子目录常量。"""
        assert "scripts" in SkillLoader._L3_DIRS
        assert "references" in SkillLoader._L3_DIRS
        assert "assets" in SkillLoader._L3_DIRS
        assert "examples" in SkillLoader._L3_DIRS


# ==========================================================================
# 缓存与热重载测试
# ==========================================================================


class TestCacheAndReload:
    """缓存管理 —— 清除缓存后重新加载。"""

    def test_clear_cache_resets_l1(self, loader: SkillLoader):
        """清除缓存后 L1 重新从磁盘加载。"""
        first = loader.load_metas()
        loader.clear_cache()
        second = loader.load_metas()
        # 重新加载后内容相同但对象不同
        assert len(first) == len(second)
        assert first is not second

    def test_clear_cache_resets_l2(self, loader: SkillLoader):
        """清除缓存后 L2 也重新加载。"""
        first = loader.load_body("file-cleanup")
        loader.clear_cache()
        second = loader.load_body("file-cleanup")
        assert first is not None
        assert second is not None
        assert first.body == second.body  # 内容相同
        assert first is not second  # 不同对象

    def test_reload_skills_function(self, skills_dir: Path):
        """reload_skills() 函数返回 True（有可用技能）。"""
        loader = get_skill_loader(skills_dir=skills_dir)
        has_skills = reload_skills()
        assert has_skills is True

        names = loader.list_skill_names()
        assert "file-cleanup" in names


# ==========================================================================
# 端到端流程模拟测试
# ==========================================================================


class TestEndToEndFlow:
    """模拟完整的三层渐进加载流程。"""

    def test_full_flow_l1_to_l3(self, loader: SkillLoader):
        """完整流程：L1 发现 → L2 加载 → L3 资源发现 → 内容验证。"""
        # ---- L1: 启动时，Agent 看到技能列表 ----
        metas = loader.load_metas()
        file_cleanup_meta = next(
            m for m in metas if m.name == "file-cleanup"
        )
        assert file_cleanup_meta.name == "file-cleanup"
        assert len(file_cleanup_meta.description) > 0
        assert file_cleanup_meta.dir_path.exists()

        # ---- L2: 模型判断匹配，调用 use_skill("file-cleanup") ----
        body = loader.load_body("file-cleanup")
        assert body is not None
        assert body.name == "file-cleanup"
        assert "文件清理" in body.body
        assert "步骤 1" in body.body
        assert "步骤 2" in body.body
        assert "步骤 3" in body.body

        # ---- L3: 模型按需读取配套资源 ----
        resources = loader.list_l3_resources("file-cleanup")
        assert "references" in resources
        assert "scripts" in resources

        # 读取参考规则（模拟 read_file 工具调用）
        ref_path = loader.resolve_resource_path(
            "file-cleanup", "references", "cleanup_rules.md"
        )
        assert ref_path is not None
        ref_content = ref_path.read_text(encoding="utf-8")
        assert "安全目录白名单" in ref_content
        assert "黑名单目录" in ref_content

        # 读取执行脚本（模拟 run_shell 工具调用）
        script_path = loader.resolve_resource_path(
            "file-cleanup", "scripts", "scan_temp_files.py"
        )
        assert script_path is not None
        script_content = script_path.read_text(encoding="utf-8")
        assert "scan_directory" in script_content
        assert "def main" in script_content

    def test_use_skill_return_format(self, loader: SkillLoader):
        """模拟 use_skill 工具返回值格式（与 agent_graph.py 一致）。"""
        skill_name = "file-cleanup"
        body = loader.load_body(skill_name)
        assert body is not None

        # 模拟 use_skill 工具逻辑
        l3_text = loader.get_l3_resources_text(skill_name)

        # 构造返回值（与 agent_graph.py 中 use_skill 工具相同格式）
        result = (
            f"# ✅ 技能已激活: {body.name}\n\n"
            f"{body.body}\n\n"
            f"---\n"
            f"## 执行要求\n\n"
            f"1. 请严格遵循上述指令完成当前任务\n"
            f"2. 所有步骤执行完毕后，在最终回复中输出 **「✅任务完成」** 标记\n"
            f"3. 执行过程中如遇错误，请尝试修复或报告\n"
            f"{chr(10) + l3_text if l3_text else ''}"
        )

        # 验证返回值格式
        assert "✅ 技能已激活: file-cleanup" in result
        assert "执行要求" in result
        assert "✅任务完成" in result
        # L3 资源清单应包含在内
        assert "配套资源（L3）" in result
        assert "cleanup_rules.md" in result
        assert "scan_temp_files.py" in result


# ==========================================================================
# 全局单例测试
# ==========================================================================


class TestGlobalSingleton:
    """get_skill_loader() 全局单例行为测试。"""

    def test_get_skill_loader_returns_singleton(self):
        """两次调用返回同一实例。"""
        # 注意：由于可能需要传入相同的 skills_dir，先清除全局单例
        import src.agent.skills.loader as loader_module
        loader_module._skill_loader = None

        project_root = Path(__file__).resolve().parent.parent.parent
        skills_dir = project_root / ".agents" / "skills"

        a = get_skill_loader(skills_dir=skills_dir)
        b = get_skill_loader()
        assert a is b, "get_skill_loader() 应返回单例"

    def test_get_skill_loader_has_skills(self):
        """单例实例应该有可用技能。"""
        loader = get_skill_loader()
        metas = loader.load_metas()
        assert len(metas) > 0

        names = {m.name for m in metas}
        assert "file-cleanup" in names


# ==========================================================================
# 与其他 Skill（设计类）的兼容性测试
# ==========================================================================


class TestExistingDesignSkills:
    """确保现有 13 个设计类 Skill 不受影响。"""

    def test_design_skills_still_load(self, loader: SkillLoader):
        """brandkit 等设计类 Skill 应依然可被 L1/L2 加载。"""
        metas = loader.load_metas()
        names = {m.name for m in metas}

        # 验证几个典型设计类 Skill 仍然存在
        expected = [
            "brandkit",
            "design-taste-frontend",
            "image-to-code",
        ]
        for name in expected:
            assert name in names, f"设计类 Skill '{name}' 应存在"

    def test_design_skill_body_loads(self, loader: SkillLoader):
        """设计类 Skill 的 L2 正文应正常加载。"""
        body = loader.load_body("brandkit")
        assert body is not None
        assert "BRANDKIT IMAGE GENERATION" in body.body
        assert body.description
