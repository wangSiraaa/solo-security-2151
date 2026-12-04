"""虚构剧团盘：周末场、另一班的盘、老师的公开合成剧本。

盘格式与阅卷台夹具完全一致（``directory.idx`` + ``operation_log.jsonl`` +
``blocks/`` + ``layout.json``），另加一份 ``stage_notes.json`` 声明每段台词的
卷代与版权许可。该说明文件同样进入接盘物理清单哈希，不改变核心盘结构。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from ..disk import LAYOUT_NAME


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _layout(root: Path, pages: Dict[str, str]) -> None:
    _write(
        root / LAYOUT_NAME,
        json.dumps(
            {"pages": {pid: {"block": blk, "index": 0} for pid, blk in pages.items()}},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )


def _notes(root: Path, notes: Dict[str, object]) -> None:
    _write(root / "stage_notes.json", json.dumps(notes, ensure_ascii=False, indent=2) + "\n")


def write_weekend_show(root: str | Path) -> Path:
    """鸿云小剧团周末场：原词、获准替词（同名新卷代）、获准导演补记。"""
    root = Path(root) / "weekend-show"
    _write(
        root / "directory.idx",
        """# FDIDX/1
T001|老团长临别独白.txt|BLK010|P010
T002|巷口重逢.txt|BLK020|P020
""",
    )
    _write(
        root / "operation_log.jsonl",
        """{"tx":"TX2001","op":"add","entry_id":"T003","name":"谢幕致意-导演补记.txt","block_id":"BLK030","pages":["P030"]}
{"tx":"TX2002","op":"add","entry_id":"T002B","name":"巷口重逢.txt","block_id":"BLK021","pages":["P022"]}
""",
    )
    _write(root / "blocks" / "BLK010.txt", "P010 公演原词：老团长临别的一段独白（G1 已签认）。\n")
    _write(root / "blocks" / "BLK020.txt", "P020 公演原词：巷口重逢，旧版台词（G1 已签认）。\n")
    _write(root / "blocks" / "BLK021.txt", "P022 获准替词：巷口重逢，周末开演前批准的新版（G2）。\n")
    _write(root / "blocks" / "BLK030.txt", "P030 演后补写的导演批注，已获准纳入工作目录。\n")
    _layout(root, {"P010": "BLK010", "P020": "BLK020", "P022": "BLK021", "P030": "BLK030"})
    _notes(
        root,
        {
            "troupe": "鸿云小剧团",
            "lines": {
                "T001": {
                    "title": "老团长临别独白.txt",
                    "generation": "G1",
                    "license": "公演原词许可-CC-BY",
                    "staged": True,
                },
                "T002": {
                    "title": "巷口重逢.txt",
                    "generation": "G1",
                    "license": "公演原词许可-CC-BY",
                    "staged": True,
                },
                "T002B": {
                    "title": "巷口重逢.txt",
                    "generation": "G2",
                    "license": "周末场替词专项许可",
                    "staged": False,
                    "substitute_for": "T002",
                },
                "T003": {
                    "title": "谢幕致意-导演补记.txt",
                    "generation": "G1-note",
                    "license": "导演批注有限许可",
                    "staged": False,
                },
            },
        },
    )
    return root


def write_road_troupe(root: str | Path) -> Path:
    """另一个班（路演班）的盘：其私有保密排练不得进入本班正式台本。"""
    root = Path(root) / "road-troupe"
    _write(
        root / "directory.idx",
        """# FDIDX/1
R001|赶路开场.txt|BLK101|P101
""",
    )
    _write(root / "operation_log.jsonl", "# no committed operations\n")
    _write(root / "blocks" / "BLK101.txt", "P101 路演班自己的公开开场词。\n")
    _layout(root, {"P101": "BLK101"})
    _notes(
        root,
        {
            "troupe": "路演班",
            "lines": {
                "R001": {
                    "title": "赶路开场.txt",
                    "generation": "G1",
                    "license": "路演班公演原词许可",
                    "staged": True,
                }
            },
        },
    )
    return root


def write_public_class_play(root: str | Path) -> Path:
    """老师使用的另一个公开合成剧本；含私有工作页与同名获准出处。"""
    root = Path(root) / "public-class-play"
    _write(
        root / "directory.idx",
        """# FDIDX/1
C001|课堂开场白.txt|BLK201|P201
""",
    )
    _write(
        root / "operation_log.jsonl",
        """{"tx":"TX3001","op":"add","entry_id":"C003","name":"课堂收束语-获准补记.txt","block_id":"BLK203","pages":["P203"]}
{"tx":"TX3002","op":"add","entry_id":"C002B","name":"课堂双人对白.txt","block_id":"BLK202B","pages":["P204"]}
""",
    )
    _write(root / "blocks" / "BLK201.txt", "P201 公开合成剧本的课堂开场白（已公演原词）。\n")
    _write(root / "blocks" / "BLK202B.txt", "P204 课堂双人对白的获准出处版本（G2 替词专项许可）。\n")
    _write(root / "blocks" / "BLK203.txt", "P203 课堂收束语，演后获准补记。\n")
    _layout(root, {"P201": "BLK201", "P204": "BLK202B", "P203": "BLK203"})
    _notes(
        root,
        {
            "troupe": "公开教学合成剧场",
            "lines": {
                "C001": {
                    "title": "课堂开场白.txt",
                    "generation": "G1",
                    "license": "公开剧本原词许可",
                    "staged": True,
                },
                "C002B": {
                    "title": "课堂双人对白.txt",
                    "generation": "G2",
                    "license": "替词专项许可",
                    "staged": False,
                },
                "C002": {
                    "title": "课堂双人对白.txt",
                    "generation": "WORK",
                    "license": "原卷私有工作页（未公开）",
                    "staged": False,
                    "note": "运行期由调查员写入私有 COW 层；最终分类以阅卷台结论为准",
                },
                "C003": {
                    "title": "课堂收束语-获准补记.txt",
                    "generation": "G1-note",
                    "license": "导演批注有限许可",
                    "staged": False,
                },
            },
        },
    )
    return root


def write_theater_fixtures(root: str | Path) -> Dict[str, Path]:
    base = Path(root)
    return {
        "weekend_show": write_weekend_show(base),
        "road_troupe": write_road_troupe(base),
        "public_class_play": write_public_class_play(base),
    }
