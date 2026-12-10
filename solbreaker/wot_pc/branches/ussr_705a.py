"""Declarative specs for the Soviet Object 705A heavy tank branch (IS-M, Obj. 705, Obj. 705A)."""
from __future__ import annotations

from pathlib import Path

from ..pipeline import ShellOverride, StockSpec
from ..tracked import TrackedSpec, install_tracked_vehicle


USSR_705A_BRANCH_SPECS: dict[str, TrackedSpec] = {
    'R139_IS_M': TrackedSpec(
        tag='R139_IS_M', user_name='IS-M', user_name_ru='ИС-М', tier=8,
        vehicle_id=218, chassis_id=2011, turret_id=2011, gun_id=2011,
        gun_tag='_122mm_D_25BM_ISM', gun_template='_122mm_BL-9',
        speed_fwd=35, speed_bwd=15, hull_hp=1400, turret_hp=350, armor_mm=120,
        reload_s=10.6, aim_s=2.3, disp=0.38, vision_m=240, price=2550000,
        tree_row=6, tex_stem='IS_M', icon_pad=0.72,
        parent_unlock=('IS', 78000),
        next_unlock=('R153_Object_705', 165000),
        rotation_speed=30, turret_rotation_speed=26,
        stock=StockSpec(
            chassis_id=2021, chassis_xp=15000,
            engine_stock_id=1011, engine_top_id=1012,
            engine_stock_tag='M_40_650_ISM', engine_top_tag='M_40_750_ISM',
            engine_power_stock=650, engine_power_top=750, engine_xp=18000,
            gun_id=2021, gun_tag='_122mm_D_25T_ISM', gun_template='_122mm_D25TA',
            gun_prim='Gun_04', gun_reload_s=11.4, gun_aim_s=2.5, gun_disp=0.40, gun_xp=22000,
            turret_id=2021, turret_hp_stock=280, turret_vision_stock=230, turret_xp=16500,
        ),
    ),
    'R153_Object_705': TrackedSpec(
        tag='R153_Object_705', user_name='Object 705', user_name_ru='Объект 705', tier=9,
        vehicle_id=219, chassis_id=2012, turret_id=2012, gun_id=2012,
        gun_tag='_130mm_S_70_705', gun_template='_130mm_S-70',
        speed_fwd=40, speed_bwd=15, hull_hp=1720, turret_hp=430, armor_mm=155,
        reload_s=11.4, aim_s=2.3, disp=0.38, vision_m=245, price=3600000,
        tree_row=6, tex_stem='Object_705', icon_pad=0.75,
        next_unlock=('R145_Object_705_A', 260000),
        rotation_speed=28, turret_rotation_speed=25,
        stock=StockSpec(
            chassis_id=2022, chassis_xp=24500,
            engine_stock_id=1013, engine_top_id=1014,
            engine_stock_tag='TD_30_705', engine_top_tag='KCH_30_705',
            engine_power_stock=950, engine_power_top=1100, engine_xp=29000,
            gun_id=2022, gun_tag='_122mm_BL_13_1_705', gun_template='_122mm_BL-13-1',
            gun_prim='Gun_04', gun_reload_s=10.2, gun_aim_s=2.2, gun_disp=0.37, gun_xp=42000,
            turret_id=2022, turret_hp_stock=350, turret_vision_stock=235, turret_xp=27000,
        ),
    ),
    'R145_Object_705_A': TrackedSpec(
        tag='R145_Object_705_A', user_name='Object 705A', user_name_ru='Объект 705А', tier=10,
        vehicle_id=220, chassis_id=2013, turret_id=2013, gun_id=2013,
        gun_tag='_152mm_M_51_705A', gun_template='_152mm_M64',
        speed_fwd=40, speed_bwd=15, hull_hp=2040, turret_hp=510, armor_mm=175,
        reload_s=16.5, aim_s=2.4, disp=0.39, vision_m=250, price=6100000,
        tree_row=6, tex_stem='Object_705_A', icon_pad=0.76,
        rotation_speed=28, turret_rotation_speed=24,
        custom_shells=(
            ShellOverride('_152mm_AP_705A', 2201, 650, 280),
            ShellOverride('_152mm_HEAT_705A', 2202, 560, 340, 340),
            ShellOverride('_152mm_HE_705A', 2203, 880, 85, 85),
        ),
    ),
}


def install_ussr_705a_branch(packages_dir: Path, client_dir: Path, *, tanks: list[str] | None = None, render_icons: bool = True) -> list[dict]:
    packages_dir = Path(packages_dir)
    selected = tanks or list(USSR_705A_BRANCH_SPECS.keys())
    return [install_tracked_vehicle(packages_dir, client_dir, USSR_705A_BRANCH_SPECS[t], render_icons=render_icons) for t in selected]
