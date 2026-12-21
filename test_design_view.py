"""Tests for the v5 3D design view (headless rendering)."""
import matplotlib
matplotlib.use("Agg")

import pit_design as pd
import design_view as dv


def test_auto_exaggeration_shallow_pit():
    d = pd.generate_design(pd.PitParams(shape="rectangle", length_m=200,
                                        width_m=100, depth_m=5, bench_height_m=2.5))
    ex = dv.auto_exaggeration(d)
    assert 5.0 <= ex <= 10.0  # benches must be visible


def test_auto_exaggeration_deep_pit_is_true_scale():
    d = pd.generate_design(pd.PitParams(length_m=120, width_m=150, depth_m=50,
                                        bench_height_m=5, berm_width_m=2, pay_top_depth_m=5,
                                        pay_thickness_m=20))
    assert dv.auto_exaggeration(d) == 1.0


def test_wall_quads_cover_pay_and_ob():
    d = pd.generate_design(pd.PitParams())
    quads, colours = dv._wall_quads(d)
    assert len(quads) == len(colours) > 20
    # both OB-brown-ish and PAY-gold-ish faces exist (gold has high R+G, low B)
    assert any(c[0] > 0.7 and c[1] > 0.5 and c[2] < 0.45 for c in colours)
    assert any(c[2] < c[0] and c[1] < 0.62 for c in colours)


def test_ramp_is_ribbon_with_width():
    d = pd.generate_design(pd.PitParams())
    quads, colours = dv._ramp_quads(d)
    assert quads and len(quads) == len(colours)
    import math
    q = quads[0]
    width = math.dist(q[0][:2], q[1][:2])
    assert abs(width - d.params.ramp_width_m) < 0.01


def test_ground_has_pit_hole_and_skirt():
    d = pd.generate_design(pd.PitParams())
    quads, colours, bounds = dv._ground_quads(d, None)
    assert len(quads) > 500
    crest = d.rings[0].points
    # no ground quad centre inside the pit opening (skirts are outside)
    for q in quads:
        cx = sum(p[0] for p in q) / 4
        cy = sum(p[1] for p in q) / 4
        cz = sum(p[2] for p in q) / 4
        if cz >= d.params.surface_elev_m - 0.01:
            assert not pd.point_in_polygon(cx, cy, crest)
    # skirt reaches below pit floor
    assert min(p[2] for q in quads for p in q) < \
        d.params.surface_elev_m - d.params.depth_m


def test_render_figure_headless(tmp_path):
    d = pd.generate_design(pd.PitParams())
    fig, ex = dv.render_design_figure(d)
    assert ex == dv.auto_exaggeration(d)
    out = tmp_path / "design.png"
    fig.savefig(out, dpi=80)
    assert out.stat().st_size > 20000


def test_exaggeration_clamped():
    d = pd.generate_design(pd.PitParams())
    fig, ex = dv.render_design_figure(d, exaggeration=99)
    assert ex == 10.0
    fig, ex = dv.render_design_figure(d, exaggeration=1)
    assert ex == 1.0
