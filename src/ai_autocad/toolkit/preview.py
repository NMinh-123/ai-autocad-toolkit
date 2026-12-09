"""Render DXF -> PNG để người dùng hoặc mô hình thị giác (VLM) soát bản vẽ."""
from __future__ import annotations


def render_png(dxf_path: str, png_path: str, dpi: int = 110) -> str:
    import ezdxf
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    doc = ezdxf.readfile(dxf_path)
    fig = plt.figure(figsize=(10, 12))
    ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace())
    fig.savefig(png_path, dpi=dpi)
    plt.close(fig)
    return png_path
