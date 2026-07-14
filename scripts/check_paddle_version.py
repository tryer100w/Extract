import paddle
print(f"PaddlePaddle version: {paddle.__version__}")
print(f"Is compiled with CUDA: {paddle.device.is_compiled_with_cuda()}")