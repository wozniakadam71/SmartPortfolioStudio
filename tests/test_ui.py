import unittest

import pandas as pd
import plotly.graph_objects as go

from src.ui import (
    ASSET_COLOR_MAP,
    CHART_COLORS,
    THEME,
    apply_column_style,
    style_plotly_chart,
    style_signed_pnl,
    style_tx_type,
)


class TestUIHelpers(unittest.TestCase):
    def test_palettes_defined(self):
        self.assertIn("gold", THEME)
        self.assertTrue(all(v.startswith("#") for v in ASSET_COLOR_MAP.values()))
        self.assertGreaterEqual(len(ASSET_COLOR_MAP), 4)
        self.assertGreaterEqual(len(CHART_COLORS), 6)
        self.assertTrue(all(c.startswith("#") for c in CHART_COLORS))

    def test_style_signed_pnl(self):
        self.assertIn("#10B981", style_signed_pnl(125.5))
        self.assertIn("#F43F5E", style_signed_pnl(-0.01))
        self.assertIn("#94A3B8", style_signed_pnl(0))
        self.assertIn("#94A3B8", style_signed_pnl(True))
        self.assertIn("#94A3B8", style_signed_pnl("n/a"))

    def test_style_tx_type(self):
        self.assertIn("#10B981", style_tx_type("BUY"))
        self.assertIn("#10B981", style_tx_type("buy"))
        self.assertIn("#F43F5E", style_tx_type("SELL"))
        self.assertIn("#D4AF37", style_tx_type("DIVIDEND"))
        self.assertIn("#38BDF8", style_tx_type("OBLIGACJE"))
        self.assertIn("#CBD5E1", style_tx_type("OTHER"))

    def test_apply_column_style(self):
        df = pd.DataFrame({"Typ": ["BUY", "SELL"], "Zysk": [10.0, -5.0]})
        styler = apply_column_style(df.style, style_signed_pnl, subset=["Zysk"])
        styler = apply_column_style(styler, style_tx_type, subset=["Typ"])
        rendered = styler.to_html()
        self.assertIn("#10B981", rendered)
        self.assertIn("#F43F5E", rendered)

    def test_style_plotly_chart_line(self):
        fig = go.Figure(go.Scatter(x=[1, 2], y=[3, 4], mode="lines"))
        out = style_plotly_chart(
            fig,
            height=350,
            title="Test Line",
            showlegend=True,
            hovermode="x unified",
        )
        self.assertIs(out, fig)
        self.assertEqual(out.layout.height, 350)
        self.assertEqual(out.layout.title.text, "Test Line")
        self.assertEqual(out.layout.hovermode, "x unified")
        self.assertEqual(out.layout.paper_bgcolor, "rgba(0,0,0,0)")
        self.assertEqual(out.layout.plot_bgcolor, "rgba(0,0,0,0)")
        self.assertFalse(out.layout.xaxis.showgrid)
        self.assertTrue(out.layout.yaxis.showgrid)

    def test_style_plotly_chart_pie(self):
        fig = go.Figure(go.Pie(labels=["A", "B"], values=[60, 40]))
        style_plotly_chart(fig, height=320, is_pie=True)
        self.assertEqual(fig.layout.height, 320)
        self.assertEqual(fig.data[0].marker.line.color, "#0B0F17")

    def test_style_plotly_chart_polar(self):
        fig = go.Figure(go.Scatterpolar(r=[1, 2], theta=["A", "B"]))
        style_plotly_chart(fig, height=300, showlegend=False, is_polar=True)
        self.assertEqual(fig.layout.polar.bgcolor, "rgba(0,0,0,0)")
        self.assertFalse(fig.layout.showlegend)

    def test_style_plotly_chart_heatmap(self):
        fig = go.Figure(go.Heatmap(z=[[1, 0], [0, 1]]))
        style_plotly_chart(fig, height=580, is_heatmap=True)
        self.assertEqual(fig.layout.height, 580)
        self.assertFalse(fig.layout.xaxis.showgrid)
        self.assertFalse(fig.layout.yaxis.showgrid)


if __name__ == "__main__":
    unittest.main()
