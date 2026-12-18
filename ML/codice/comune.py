"""Shared by the three networks: precise reading of the keypoints from the heatmaps.

DARK method (Zhang et al., CVPR 2020): the map is smoothed with a Gaussian,
its logarithm is taken, and a second-order Taylor expansion around the maximum
gives the centre with sub-pixel precision.
The returned coordinates are in HEATMAP pixels (multiply by 4 for the crop):
during training, point p of the crop becomes the centre p/4 of the heatmap.
"""
import math

import torch
import torch.nn.functional as F


def _gaussiana(sigma):
    r = int(math.ceil(3 * sigma))
    t = torch.arange(-r, r + 1, dtype=torch.float32)
    g = torch.exp(-t ** 2 / (2 * sigma ** 2))
    g = g / g.sum()
    return (g[:, None] * g[None, :])[None, None], r


def punti_dark(m, sigma):
    """m: heatmaps (n, j, h, w). Returns (n, j, 2) coordinates in heatmap pixels and (n, j) confidence."""
    m = m.float().cpu()
    n, j, h, w = m.shape
    val, idx = m.reshape(n, j, -1).max(-1)
    x, y = idx % w, idx // w
    k, r = _gaussiana(sigma)
    ms = F.conv2d(F.pad(m.reshape(n * j, 1, h, w), (r, r, r, r), mode="replicate"), k).reshape(n, j, h, w)
    ms = ms.clamp(min=1e-10).log()
    xi, yi = x.clamp(1, w - 2), y.clamp(1, h - 2)
    b = torch.arange(n)[:, None].expand(n, j)
    c = torch.arange(j)[None].expand(n, j)

    def Lg(dy, dx):
        return ms[b, c, yi + dy, xi + dx]

    dx = 0.5 * (Lg(0, 1) - Lg(0, -1))
    dy = 0.5 * (Lg(1, 0) - Lg(-1, 0))
    dxx = Lg(0, 1) - 2 * Lg(0, 0) + Lg(0, -1)
    dyy = Lg(1, 0) - 2 * Lg(0, 0) + Lg(-1, 0)
    dxy = 0.25 * (Lg(1, 1) - Lg(1, -1) - Lg(-1, 1) + Lg(-1, -1))
    det = dxx * dyy - dxy * dxy
    ok = (det > 1e-8) & (dxx < 0) & (dyy < 0)
    det = torch.where(ok, det, torch.ones_like(det))
    ox = torch.where(ok, -(dyy * dx - dxy * dy) / det, torch.zeros_like(det)).clamp(-1, 1)
    oy = torch.where(ok, -(dxx * dy - dxy * dx) / det, torch.zeros_like(det)).clamp(-1, 1)
    return torch.stack([xi.float() + ox, yi.float() + oy], -1), val


if __name__ == "__main__":
    # test: Gaussians with a known centre
    import random
    h, w, s = 64, 48, 2.0
    yy, xx = torch.meshgrid(torch.arange(h).float(), torch.arange(w).float(), indexing="ij")
    err_dark, err_max = [], []
    for _ in range(200):
        u, v = random.uniform(3, w - 4), random.uniform(3, h - 4)
        mm = torch.exp(-((xx - u) ** 2 + (yy - v) ** 2) / (2 * s * s)) + 0.02 * torch.rand(h, w)
        p, _ = punti_dark(mm[None, None], s)
        err_dark.append(math.hypot(p[0, 0, 0] - u, p[0, 0, 1] - v))
        i = mm.argmax()
        err_max.append(math.hypot(i % w - u, i // w - v))
    print(f"mean error (heatmap pixels): DARK {sum(err_dark)/200:.3f}, plain maximum {sum(err_max)/200:.3f}")
