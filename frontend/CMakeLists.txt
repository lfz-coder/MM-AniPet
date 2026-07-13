# ============================================================================
# AniPet — 桌面宠物伴侣应用 (C++ / Qt6 / Spine 骨骼动画)
# ============================================================================
# 编译要求：
#   - CMake >= 3.20
#   - C++17
#   - Qt 6.x (Core Gui Widgets Network Multimedia TextToSpeech Test)
#   - Spine Runtime v3.8 (已内置于 third_party/ 目录)
# ============================================================================
cmake_minimum_required(VERSION 3.20)
project(AniPet VERSION 1.0 LANGUAGES CXX)

# ── C++ 标准与 Qt 自动化 ————————————————————————————————————————
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)   # 自动处理 Qt Meta-Object Compiler
set(CMAKE_AUTORCC ON)   # 自动处理 Qt Resource Compiler

# ── Qt6 依赖（Removed: WebSockets — 改用 LangGraph SSE）——————
find_package(Qt6 REQUIRED COMPONENTS Core Gui Widgets Network Multimedia TextToSpeech Test)

# ── 源文件列表 ——————————————————————————————————————————————————
set(SOURCES
    src/main.cpp
    src/app/MainWindow.cpp
    src/pet/PetWidget.cpp
    src/pet/SpineRenderer.cpp
    src/pet/SpriteRenderer.cpp
    src/pet/DragHandler.cpp
    src/ui/ControlPanel.cpp
    src/ui/ChatWindow.cpp
    src/ui/SettingsDialog.cpp
    src/ui/KnowledgeWindow.cpp
    src/network/NetClient.cpp
    src/audio/SpeechPlayer.cpp
    src/audio/VoiceManager.cpp
    src/state/PetStatus.cpp
    src/state/ConversationManager.cpp
    src/state/DataCenter.cpp
)

# ── 头文件列表 ——————————————————————————————————————————————————
set(HEADERS
    src/app/MainWindow.h
    src/pet/PetWidget.h
    src/pet/SpineRenderer.h
    src/pet/SpriteRenderer.h
    src/pet/DragHandler.h
    src/ui/ControlPanel.h
    src/ui/ChatWindow.h
    src/ui/SettingsDialog.h
    src/ui/KnowledgeWindow.h
    src/network/NetClient.h
    src/audio/SpeechPlayer.h
    src/audio/VoiceManager.h
    src/state/PetStatus.h
    src/state/ConversationManager.h
    src/state/DataCenter.h
    src/util/MarkdownParser.h
    src/util/ThemeConstants.h
)

# ── 主可执行文件 ————————————————————————————————————————————————
add_executable(anipet ${SOURCES} ${HEADERS})

# ── Qt6 库链接 —————————————————————————————————————————————————
target_link_libraries(anipet PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Widgets
    Qt6::Network
    Qt6::Multimedia
    Qt6::TextToSpeech
)

# ── 包含路径 ———————————————————————————————————————————————————
target_include_directories(anipet PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
    ${CMAKE_CURRENT_SOURCE_DIR}/src/app
    ${CMAKE_CURRENT_SOURCE_DIR}/src/pet
    ${CMAKE_CURRENT_SOURCE_DIR}/src/ui
    ${CMAKE_CURRENT_SOURCE_DIR}/src/network
    ${CMAKE_CURRENT_SOURCE_DIR}/src/audio
    ${CMAKE_CURRENT_SOURCE_DIR}/src/state
    ${CMAKE_CURRENT_SOURCE_DIR}/src/util
)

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
