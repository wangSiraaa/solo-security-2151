"""剧团/舞台域权限。

这些权限只用于 :mod:`forensic_desk.theater` 的演出编排，不改动阅卷台核心
权限集合（:data:`forensic_desk.authz.ALL_PERMISSIONS`）。剧团层通过既有
只追加台账的 ``AUTHORIZATION_AMENDMENT`` 记录授予或撤销它们。
"""

from __future__ import annotations

# 演员在台侧演练（排练/试读）的资格。
REHEARSE_ON_STAGE = "rehearse_on_stage"
# 演员在公开场次正式上台的准演许可。
PERFORM_IN_PUBLIC = "perform_in_public"
# 编校席出具跨场差异表/练习单等公开编校材料。
PUBLISH_EDITORIAL_MATERIAL = "publish_editorial_material"

THEATER_PERMISSIONS = {
    REHEARSE_ON_STAGE,
    PERFORM_IN_PUBLIC,
    PUBLISH_EDITORIAL_MATERIAL,
}
