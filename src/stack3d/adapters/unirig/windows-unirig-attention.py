"""UniRig cross-attention with original checkpoint parameter names, via PyTorch SDPA."""
import torch
from torch import nn
from torch.nn.functional import scaled_dot_product_attention


class MHA(nn.Module):
    def __init__(self, embed_dim, num_heads, cross_attn):
        super().__init__()
        if not cross_attn or embed_dim % num_heads:
            raise ValueError("Only UniRig cross-attention is supported")
        self.heads = num_heads
        self.width = embed_dim // num_heads
        self.Wq = nn.Linear(embed_dim, embed_dim)
        self.Wkv = nn.Linear(embed_dim, 2 * embed_dim)
        self.out_proj = nn.Linear(embed_dim, embed_dim)

    def forward(self, x, x_kv):
        batch, length, hidden = x.shape
        q = self.Wq(x).reshape(batch, length, self.heads, self.width).transpose(1, 2)
        k, v = self.Wkv(x_kv).reshape(batch, -1, 2, self.heads, self.width).unbind(2)
        result = scaled_dot_product_attention(q, k.transpose(1, 2), v.transpose(1, 2))
        return self.out_proj(result.transpose(1, 2).reshape(batch, length, hidden))
