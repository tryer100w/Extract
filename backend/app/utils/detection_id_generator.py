"""detection_id 后端确定性生成工具.

约束:
- 同一 (slot_id, idx) 在任意次回放下产出相同 detection_id
- 幂等性完全交给 ON CONFLICT (detection_id) DO UPDATE 保障
- 不消费 LLM 返回的 detection_id(其不稳定会破坏幂等)

格式:{slot_id}_det_{idx:03d}
- slot_id: 业务上唯一标识仓位(如 page_001_roi_001_slot_002)
- idx: 仓内元件顺序(0-based,3 位补零)
"""
from __future__ import annotations


def build_detection_id(slot_id: str, idx: int) -> str:
    """统一 detection_id 格式:{slot_id}_det_{idx:03d}.

    参数:
        slot_id: 仓位 ID,非空
        idx: 元件在仓内的顺序(0-based)

    返回:
        detection_id,符合 VARCHAR(64) 约束

    异常:
        ValueError: slot_id 为空
    """
    if not slot_id:
        raise ValueError("slot_id 不能为空")
    return f"{slot_id}_det_{int(idx):03d}"