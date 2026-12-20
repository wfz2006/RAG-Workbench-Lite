# 第三方组件与许可

本项目使用以下主要第三方组件，完整许可文本随各组件发布：

- **Python 3.12**：Python Software Foundation License 2.0，便携包内见 `runtime/LICENSE.txt`。
- **BAAI/bge-small-zh-v1.5**：MIT License，模型由北京智源人工智能研究院发布；ONNX 量化版本来自 Hugging Face 上的 Xenova 转换仓库。
- **ONNX Runtime**：MIT License。
- **NumPy**：BSD 3-Clause License。
- **Flask / Waitress / Pydantic / pypdf / python-dotenv / filelock** 等：各自的开源许可，便携包内详见 `runtime/Lib/site-packages/*.dist-info` 中的 LICENSE 文件。

本项目在核心实现上保持精简技术栈：向量检索基于 NumPy 实现，分词使用内置的纯 Python WordPiece 实现，大模型接口调用基于 Python 标准库 `urllib` 实现。

本项目源码基于 MIT License 开源，详见根目录 LICENSE 文件。
