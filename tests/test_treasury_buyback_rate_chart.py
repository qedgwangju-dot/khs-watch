"""Offline chart and delivery tests; no Telegram or network calls."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import treasury_buyback_execution_watch as watch
import treasury_buyback_rate_chart as chart


def fixture():
    raw = [
        ("2026-12-01",4.84,5.06,5.46,5.41),
        ("2026-12-02",4.86,5.07,5.46,5.42),
        ("2026-12-03",4.86,5.08,5.47,5.42),
        ("2026-12-04",4.79,5.01,5.42,5.37),
        ("2026-12-07",4.79,5.01,5.41,5.37),
        ("2026-12-08",4.83,5.01,5.42,5.38),
        ("2026-12-09",4.78,4.92,5.35,5.31),
    ]
    rows = [dict(zip(("date","2y","10y","20y","30y"), row)) for row in raw]
    with patch.object(watch, "official_curve_rows", return_value=rows):
        result = watch.official_yield_persistence("2026-12-02",5)
    title, body, detail = watch.build_persistence_followup("2026-12-02",5,result)
    return rows, detail, f"<b>{title}</b>\n\n{body}"


def run():
    from PIL import Image
    rows, detail, caption = fixture()
    assert detail["reaction"]["history"] == rows
    r = detail["reaction"]
    assert [round(r["since_operation_bp"][k]) for k in chart.TENORS] == [-8,-15,-11,-11]
    assert [round(r["since_pre_operation_bp"][k]) for k in chart.TENORS] == [-6,-14,-11,-10]
    assert len(caption.encode("utf-16-le"))//2 <= 1024
    with tempfile.TemporaryDirectory() as directory:
        photo = Path(directory)/"chart.png"
        chart.render(detail, photo)
        with Image.open(photo) as image:
            assert image.size == (1280,1370) and image.format == "PNG"
        bad = dict(detail)
        bad["reaction"] = dict(r, history=rows[:-1])
        try:
            chart.render(bad, Path(directory)/"bad.png")
        except ValueError:
            pass
        else:
            raise AssertionError("Incomplete chart history accepted")

        calls = []
        def post(token, chat, text, image):
            calls.append((text,image))
            message = {"chat":{"id":123}, "message_id":456}
            if image:
                message["photo"]=[{"file_id":"fixture"}]
            return {"ok":True,"result":message}
        receipt = chart.deliver("fixture","123",caption,detail,photo,post=post)
        assert receipt["delivery_format"] == "photo" and receipt["chat_id_match"]
        assert len(calls) == 1 and calls[0] == (caption, photo)
        assert chart.deliver("fixture","123",caption,detail,photo.with_name("missing.png"),post=post)["chart_fallback"]
        assert chart.deliver("fixture","123",caption,{"mode":"execution"},photo,post=post)["delivery_format"] == "text"
        assert chart.deliver("fixture","123",caption+"x"*1024,detail,photo,post=post)["chart_fallback"]
        before = len(calls)
        try:
            chart.deliver("fixture","999",caption,detail,photo,post=post)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Mismatched recipient accepted")
        assert len(calls) == before+1  # Never resend after ambiguous/rejected photo.
    print("buyback rate chart regression: official data, PNG, caption, fallback, recipient and single-request tests passed")


if __name__ == "__main__":
    run()
