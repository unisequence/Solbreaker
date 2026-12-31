"""Declarative specs for the Soviet Object 430U heavy-armored medium tank branch (Obj. 430, Obj. 430U)."""
from __future__ import annotations

from pathlib import Path

from ..pipeline import ShellOverride, StockSpec
from ..tracked import TrackedSpec, install_tracked_vehicle


USSR_430U_BRANCH_SPECS: dict[str, TrackedSpec] = {
    'R96_Object_430': TrackedSpec(
        tag='R96_Object_430', user_name='Object 430', user_name_ru='Объект 430', tier=9,
        vehicle_id=225, chassis_id=2017, turret_id=2017, gun_id=2017,
        gun_tag='_122mm_D_25TS_430', gun_template='_122mm_BL-9',
        gun_effects='wpn_shot_large_mb',
        vehicle_class='mediumTank',
        engine_template='V-55', default_engine='V-55',
        speed_fwd=50, speed_bwd=18, hull_hp=1320, turret_hp=330, armor_mm=120,
        reload_s=10.2, aim_s=2.2, disp=0.40, vision_m=245, price=3550000,
        tree_row=9, tex_stem='Object_430', icon_pad=0.75, recoil_mask_depth=0.35,
        parent_unlock=('T-44', 165000),
        next_unlock=('R148_Object_430_U', 250000),
        rotation_speed=44, turret_rotation_speed=36,
        fit_track_chains=True, use_wheel_bones=True,
        stock=StockSpec(
            chassis_id=2025, chassis_xp=24000,
            engine_stock_id=1019, engine_top_id=1020,
            engine_stock_tag='_5TD_430', engine_top_tag='_5TDF_430',
            engine_power_stock=580, engine_power_top=640, engine_xp=28000,
            gun_id=2025, gun_tag='_100mm_D_54TS_430', gun_template='_100mm_D54_obr_45',
            gun_prim='Gun_01', gun_reload_s=8.2, gun_aim_s=2.1, gun_disp=0.36, gun_xp=42000,
        ),
        custom_shells=(
            ShellOverride('_122mm_AP_430', 2404, 400, 238, 224, caliber_mm=122),
            ShellOverride('_122mm_HEAT_430', 2405, 340, 290, 290, caliber_mm=122),
            ShellOverride('_122mm_HE_430', 2406, 500, 68, 68, caliber_mm=122),
        ),
        description='Soviet heavily armored assault medium tank (Solbreaker)',
        description_ru='Советский тяжелобронированный штурмовой средний танк IX уровня.',
    ),
    'R148_Object_430_U': TrackedSpec(
        tag='R148_Object_430_U', user_name='Object 430U', user_name_ru='Объект 430У', tier=10,
        vehicle_id=226, chassis_id=2018, turret_id=2018, gun_id=2018,
        gun_tag='_122mm_M62_T2U_430U', gun_template='_122mm_M62-T2',
        gun_effects='wpn_shot_large_mb',
        vehicle_class='mediumTank',
        engine_template='V-55', default_engine='V-55',
        speed_fwd=50, speed_bwd=18, hull_hp=1560, turret_hp=390, armor_mm=160,
        reload_s=10.6, aim_s=2.1, disp=0.39, vision_m=250, price=6100000,
        tree_row=9, tex_stem='Object_430_U', icon_pad=0.76, recoil_mask_depth=0.45,
        rotation_speed=42, turret_rotation_speed=35,
        fit_track_chains=True, use_wheel_bones=True,
        custom_shells=(
            ShellOverride('_122mm_AP_430U', 2407, 440, 252, 238, caliber_mm=122),
            ShellOverride('_122mm_HEAT_430U', 2408, 380, 330, 330, caliber_mm=122),
            ShellOverride('_122mm_HE_430U', 2409, 530, 68, 68, caliber_mm=122),
        ),
        description='Soviet heavily armored assault medium tank with a 122 mm gun (Solbreaker)',
        description_ru='Советский штурмовой средний танк X уровня с тяжёлым бронированием и 122-мм орудием.',
    ),
}


def install_ussr_430u_branch(
    packages_dir: Path, client_dir: Path, *, tanks: list[str] | None = None, render_icons: bool = True
) -> list[dict]:
    packages_dir = Path(packages_dir)
    selected = tanks or list(USSR_430U_BRANCH_SPECS.keys())
    return [install_tracked_vehicle(packages_dir, client_dir, USSR_430U_BRANCH_SPECS[t], render_icons=render_icons)
            for t in selected]
