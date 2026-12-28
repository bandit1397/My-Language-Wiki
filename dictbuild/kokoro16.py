"""Kokoro 의 32비트 모델을, 저장은 16비트로 하고 계산은 32비트로 하는 파일로 바꾼다 (용량 절반).

처음부터 16비트로 계산하는 배포본은 어떤 문장에서 값이 넘쳐 소리가 통째로 사라졌다.
"""

from __future__ import annotations

from pathlib import Path


def convert(source: Path, target: Path) -> None:
    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    model = onnx.load(source)
    casts = []
    for tensor in model.graph.initializer:
        if tensor.data_type != TensorProto.FLOAT:
            continue
        value = numpy_helper.to_array(tensor)
        if value.size < 1024 or np.abs(value).max() > 60000:
            continue
        name = tensor.name
        tensor.CopyFrom(numpy_helper.from_array(value.astype(np.float16), name + "_half"))
        casts.append(helper.make_node("Cast", [name + "_half"], [name], name + "_cast", to=TensorProto.FLOAT))
    nodes = [*casts, *model.graph.node]
    del model.graph.node[:]
    model.graph.node.extend(nodes)
    onnx.save(model, target)
