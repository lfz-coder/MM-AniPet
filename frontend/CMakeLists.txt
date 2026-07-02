# ============================================================================
# AniPet — 桌面宠物伴侣应用 (C++ / Qt6 / Spine 骨骼动画)
# ============================================================================
# 编译要求：
#   - CMake >= 3.20
#   - C++17
#   - Qt 6.x (Core Gui Widgets Network WebSockets Multimedia TextToSpeech Test)
#   - Spine Runtime v3.8 (已内置于 third_party/ 目录)
# ============================================================================
cmake_minimum_required(VERSION 3.20)
project(AniPet VERSION 1.0 LANGUAGES CXX)

# ── C++ 标准与 Qt 自动化 ————————————————————————————————————————
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)   # 自动处理 Qt Meta-Object Compiler
set(CMAKE_AUTORCC ON)   # 自动处理 Qt Resource Compiler

# ── Qt6 依赖 ————————————————————————————————————————————————————
find_package(Qt6 REQUIRED COMPONENTS Core Gui Widgets Network WebSockets Multimedia TextToSpeech Test)

# ── 源文件列表 ——————————————————————————————————————————————————
set(SOURCES
    src/main.cpp
    src/MainWindow.cpp
    src/PetWidget.cpp
    src/ChatWindow.cpp
    src/SettingsDialog.cpp
    src/SpineRenderer.cpp
    src/SpriteRenderer.cpp
    src/DragHandler.cpp
    src/BackendClient.cpp
    src/SpeechPlayer.cpp
    src/PetStatus.cpp
    src/VoiceManager.cpp
    src/KnowledgeWindow.cpp
    src/ControlPanel.cpp
)

# ── 头文件列表 ——————————————————————————————————————————————————
set(HEADERS
    src/MainWindow.h
    src/PetWidget.h
    src/ChatWindow.h
    src/SettingsDialog.h
    src/SpineRenderer.h
    src/SpriteRenderer.h
    src/DragHandler.h
    src/BackendClient.h
    src/SpeechPlayer.h
    src/PetStatus.h
    src/VoiceManager.h
    src/KnowledgeWindow.h
    src/ControlPanel.h
    src/MarkdownParser.h
    src/ThemeConstants.h
    src/StyleSheet.h
)

# ── 主可执行文件 ————————————————————————————————————————————————
add_executable(anipet ${SOURCES} ${HEADERS})

# ── Qt6 库链接 —————————————————————————————————————————————————
target_link_libraries(anipet PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Widgets
    Qt6::Network
    Qt6::WebSockets
    Qt6::Multimedia
    Qt6::TextToSpeech
)

# ── 包含路径 ———————————————————————————————————————————————————
target_include_directories(anipet PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)

# ── 构建后复制音效资源 ————————————————————————————————————————
add_custom_command(TARGET anipet POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_directory
    "${CMAKE_CURRENT_SOURCE_DIR}/voices"
    "$<TARGET_FILE_DIR:anipet>/voices"
    COMMENT "复制音效资源..."
)

# ============================================================================
# Spine 运行时库 (spine-cpp v3.8) — 骨骼动画引擎
# ============================================================================
# Spine 是一个第三方骨骼动画库，用于渲染桌面宠物角色的 Spine 动画。
# 本项目内置 v3.8 版本以兼容现有资源数据（atlas/json/png 三元组）。
# 官方文档：https://esotericsoftware.com/spine-runtimes
# ============================================================================
set(SPINE_CPP_38_DIR "${CMAKE_CURRENT_SOURCE_DIR}/third_party/spine-cpp-3.8")
add_subdirectory(${SPINE_CPP_38_DIR} ${CMAKE_BINARY_DIR}/spine-cpp-3.8)
target_link_libraries(anipet PRIVATE spine-cpp)
target_include_directories(anipet PRIVATE ${SPINE_CPP_38_DIR}/spine-cpp/include)

# ---- Spine v3.8 独立测试（默认注释） ----
# add_executable(test_spine38 test_spine38.cpp)
# target_link_libraries(test_spine38 PRIVATE spine-cpp)
# target_include_directories(test_spine38 PRIVATE ${SPINE_CPP_38_DIR}/spine-cpp/include)

# ============================================================================
# 集成测试可执行文件（测试文件暂缺，已注释）
# ============================================================================
# add_executable(anipet_test
#     ../tests/frontend/test_backend_client.cpp
#     src/BackendClient.cpp
# )
# target_link_libraries(anipet_test PRIVATE Qt6::Core Qt6::Network Qt6::WebSockets Qt6::Test)
# target_include_directories(anipet_test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
