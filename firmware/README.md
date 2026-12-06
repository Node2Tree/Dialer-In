ESP32 / ST7796，320 × 480，USB 串口 115200。

1. 在 VS Code 打开本目录，运行任务“编译终端”或“烧录终端”。烧录前关闭占用串口的桌面程序。
2. 首次开机依次点击三个十字，每次抬手再点下一个，校准结果保存在板子中。
3. 运行项目根目录的 `start-terminal.cmd`。串口变化时，在桌面“管理”中选择端口并连接。
4. 终端选择用户、享用模式／鉴赏模式、豆子，确认配方后下发；咖啡机仍保留机器端启动确认。
5. 完成后可切换评价者，添加新评价或修改已有评价；“—”表示缺省。
6. 匿名身份或匿名冲煮仅记录四维感官，不记录个人满意度和口味方向。电脑“用户 / 豆”可将用户并入匿名；冲煮快照和感官评价保留。

电脑保存配方、冲煮快照、遥测和反馈，并执行推荐与学习。终端本地绘制界面，不传输屏幕图像。断线重试使用相同请求编号；同一推荐只能创建一次冲煮。

触摸优先探测 GT911，未发现时使用 XPT2046；最终驱动与显示方向需在实物上验证。重新校准可擦除板子的 NVS 分区，不影响电脑数据。

构建依赖由 `dependencies.lock` 固定。本机工具环境在 `environment.ps1`；其他电脑使用已配置的 ESP-IDF 终端执行 `idf.py build`。

字体：Noto Sans CJK，SIL Open Font License，见 `FONT-LICENSE.txt`。
数字字体：DejaVu Sans Mono，许可见 `MONO-LICENSE.txt`。
引脚参考：[ESP32-3248S035R](https://github.com/rzeldent/platformio-espressif32-sunton/blob/main/esp32-3248S035R.json)、[ESP32-3248S035C](https://github.com/rzeldent/platformio-espressif32-sunton/blob/main/esp32-3248S035C.json)。

鉴赏模式可调整研磨、粉水比和水温，仅允许已有验证候选组合，投豆量及其他参数保持基准配置。
感官滑块范围 0–4，满意度 1–5，步长 0.1；未触碰仍为缺省，“—”可清空。
享用模式的雷达图显示当前豆子和口味下推荐配方的预计感官强度。缺少实测时使用模型先验，图下显示已记录的个人调整方向。感官评分、可选的调整方向和满意度在同一页填写。匿名评价仅更新共享感官模型。
已有横屏触摸校准自动转换为竖屏坐标。

原生 LVGL 检查使用合成数据，不连接硬件：
```
cmake -S firmware/tests -B firmware/tests/build -G Ninja
cmake --build firmware/tests/build
ctest --test-dir firmware/tests/build --output-on-failure
```
在已设置 `IDF_PATH` 的环境运行上述命令，使用电脑的原生 C 编译器。
