# 第三方库 (Third-Party Libraries)

本项目内置的第三方库列表。

## spine-cpp-3.8

- **用途**：Spine 骨骼动画运行时库，用于渲染桌面宠物的 Spine 动画
- **版本**：v3.8
- **官网**：https://esotericsoftware.com/spine-runtimes
- **许可证**：详见 `spine-cpp-3.8/LICENSE`

### 使用方式

在 CMakeLists.txt 中通过 `add_subdirectory` 引入，编译为静态库 `spine-cpp`。
主程序 `anipet` 链接此库并使用 `spine-cpp/include` 目录下的头文件。

```cmake
set(SPINE_CPP_38_DIR "${CMAKE_CURRENT_SOURCE_DIR}/third_party/spine-cpp-3.8")
add_subdirectory(${SPINE_CPP_38_DIR} ${CMAKE_BINARY_DIR}/spine-cpp-3.8)
target_link_libraries(anipet PRIVATE spine-cpp)
target_include_directories(anipet PRIVATE ${SPINE_CPP_38_DIR}/spine-cpp/include)
```
