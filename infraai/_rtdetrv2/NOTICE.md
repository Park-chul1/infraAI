# RT-DETRv2 inference source

The Python modules in this directory derive from the Apache-2.0-licensed RT-DETR implementation by lyuwenyu. This directory is distributed under the included [Apache License](LICENSE). [Upstream source at commit df2a96c8c3a098567a1149bf0248da6efe6d495d](https://github.com/lyuwenyu/RT-DETR/tree/df2a96c8c3a098567a1149bf0248da6efe6d495d/rtdetrv2_pytorch/src)

The original locations are `nn/backbone/{common,presnet}.py` and `zoo/rtdetr/{rtdetr,rtdetrv2_decoder,hybrid_encoder,utils}.py`. The infraAI copy flattens the package, removes the training registry, auxiliary training outputs, unused imports, the v1 attention helper and pretrained-backbone downloads. The decoder requires evaluation mode. The backbone, hybrid encoder and v2 attention use the upstream inference math and parameter names.
