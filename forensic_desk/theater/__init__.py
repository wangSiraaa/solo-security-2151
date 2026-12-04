"""剧团/舞台域：把演出编排隐喻落到接盘证据分类与授权判定上。

角色与阅卷台原语的对应关系：

- 编校席（:class:`~forensic_desk.theater.editorial.EditorialDesk`）：基于
  接盘记录、已公演版本签认和出处，出具跨场差异表与可公开练习单；
- 舞台席（:class:`~forensic_desk.theater.stage.StageDesk`）：管理演员能演的
  角色、台侧演练确认、替词试读与开场回执；
- 只留馆的私有工作页对应调查员私有 COW 工作产品，永远不能自动证成可公演。
"""

from .editorial import EditorialDesk
from .fixtures import write_theater_fixtures
from .stage import StageDesk

__all__ = ["EditorialDesk", "StageDesk", "write_theater_fixtures"]
