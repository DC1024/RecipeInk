"""Generate the six example sets offline. The live database is never opened."""
import argparse
import io
import zipfile
from pathlib import Path

from PIL import Image
from app.display.content import Content
from app.display.snapshot import SnapshotItem
from app.domain.catalog import builtin_catalog
from app.domain.display import DeviceProfile, PageOptions
from app.render.cards import Layout, calibration, rotated
from tests.test_examples import fixture
from tools.benchmark import SIZES


def generate(output):
    party = fixture("party")
    selections = [SnapshotItem(**s, doc=d) for s, d in zip(party["confirm"]["items"], party["docs"])]
    options = PageOptions(pages=["overview", "prep", "details"])
    content = Content(options, selections, builtin_catalog().slots, {}, "zh-CN")
    notes = ["RecipeInk M2 · 三种饮品、四杯", "",
             "各尺寸文件夹内为正读图，按编号顺序查看。test.png 是该尺寸的方向测试卡。",
             "mount-800x480 内为固定 800×480 原生像素的设备图，按文件名的角度顺时针摆放。",
             "图片不含交互，设备能否导入取决于其图像支持。", ""]
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for w, h in SIZES:
            target = DeviceProfile(native_width=w, native_height=h, formats=["png_bw"],
                                   transport="file", local_pages=100)
            layout = Layout(content, target)
            sheets = layout.plan()
            key = f"{w}x{h}"
            notes.append(f"{key}  ·  {len(sheets)} 页")
            bundle.writestr(f"{key}/test.png", calibration(target))
            for i, sheet in enumerate(sheets, 1):
                data = layout.render(sheet, i, len(sheets)).png
                bundle.writestr(f"{key}/{i:03}-{sheet.kind}.png", data)
            if w == 800:
                for angle in (0, 90, 180, 270):
                    profile = target.model_copy(update={"mount_clockwise": angle})
                    layout = Layout(content, profile)
                    pages = layout.plan()
                    data = layout.render(pages[0], 1, len(pages)).png
                    bundle.writestr(f"mount-800x480/{angle:03}-overview.png", rotated(data, profile))
                    bundle.writestr(f"mount-800x480/{angle:03}-test.png", calibration(profile))
        bundle.writestr("README.txt", "\n".join(notes))
    with zipfile.ZipFile(output) as check:
        assert check.testzip() is None
        for path in check.namelist():
            if path.endswith(".png"):
                with Image.open(io.BytesIO(check.read(path))) as image:
                    assert image.mode == "1"
                    image.verify()
        print(len(check.namelist())-1, "PNG files verified", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)

