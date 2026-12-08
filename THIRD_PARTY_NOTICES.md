# 第三方组件与许可

本轻量版包含以下主要第三方组件，完整许可文本随各组件发布：

- **Python 3.12**：Python Software Foundation License 2.0，见 `runtime/LICENSE.txt`。
- **BAAI/bge-small-zh-v1.5**：MIT License，模型由北京智源人工智能研究院发布；ONNX 量化版本来自 Hugging Face 上的 Xenova 转换仓库。
- **ONNX Runtime**：MIT License。
- **NumPy**：BSD 3-Clause License。
- **Flask / Waitress / Pydantic / pypdf / python-dotenv / filelock** 等：各自的开源许可，详见 `runtime/Lib/site-packages/*.dist-info` 中的 LICENSE 文件。

为减小体积，本轻量版不包含 FAISS、tokenizers、OpenAI Python SDK、huggingface-hub 等组件：
向量检索改用 NumPy 实现，分词改用内置的纯 Python WordPiece 实现，大模型调用改用 Python 标准库 `urllib`。
检索结果与包含上述组件的版本逐条一致（实测分数差为 0）。

RAG Workbench 本项目代码版权归项目作者所有。
