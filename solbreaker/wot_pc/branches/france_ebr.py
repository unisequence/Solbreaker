"""Declarative specs for the French wheeled light tank branch (EBR VI-X + EBR 75 FL 10)."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ..bigworld import PackagePool
from ..pipeline import ShellOverride, StockSpec
from ..wheeled import WheeledSpec, install_wheeled_vehicle


EBR_BRANCH_SPECS: dict[str, WheeledSpec] = {
    'F109_AMD_Panhard_178B': WheeledSpec(
        tag='F109_AMD_Panhard_178B', user_name='Panhard AMD 178B', tier=6,
        vehicle_id=241, chassis_id=211, turret_id=211, gun_id=211,
        gun_tag='_75mm_SA49_178B', gun_template='_75mm_SA49',
        speed_fwd=70, speed_bwd=65, hull_hp=720, turret_hp=180, armor_mm=20,
        reload_s=4.5, aim_s=1.3, disp=0.35, vision_m=240, price=920000,
        tree_row=6, wheel_pairs=2, tex_stem='AMD_Panhard_178B', icon_pad=0.70,
        next_unlock=('F107_Hotchkiss_EBR', 52000),
        stock=StockSpec(
            chassis_id=221, chassis_xp=4500,
            engine_stock_id=221, engine_top_id=222,
            engine_stock_tag='Panhard_I_S_K_4F_II_bis', engine_top_tag='Panhard_4E',
            engine_power_stock=320, engine_power_top=380, engine_xp=5200,
            gun_id=221, gun_tag='_47mm_SA37B_ameliore', gun_template='_47mm_SA37_4',
            gun_prim='Gun_04', gun_reload_s=3.4, gun_aim_s=1.4, gun_disp=0.37, gun_xp=6800,
            turret_id=221, turret_hp_stock=130, turret_vision_stock=230, turret_xp=5500,
        ),
    ),
    'F107_Hotchkiss_EBR': WheeledSpec(
        tag='F107_Hotchkiss_EBR', user_name='Hotchkiss EBR', tier=7,
        vehicle_id=242, chassis_id=212, turret_id=212, gun_id=212,
        gun_tag='Canon_de_75mm_Vo_1000_EBR', gun_template='_75mm_SA49',
        speed_fwd=75, speed_bwd=65, hull_hp=880, turret_hp=220, armor_mm=30,
        reload_s=4.8, aim_s=1.3, disp=0.35, vision_m=245, price=1450000,
        tree_row=6, wheel_pairs=3, tex_stem='Hotchkiss_EBR', icon_pad=0.70,
        next_unlock=('F110_Lynx_6x6', 92000),
        custom_shells=(
            ShellOverride('_75mm_AP_Hotchkiss_EBR', 301, 170, 145),
            ShellOverride('_75mm_APCR_Hotchkiss_EBR', 302, 145, 195),
            ShellOverride('_75mm_HE_Hotchkiss_EBR', 303, 210, 38, 38),
        ),
        stock=StockSpec(
            chassis_id=222, chassis_xp=8500,
            engine_stock_id=223, engine_top_id=224,
            engine_stock_tag='Hotchkiss_V6_mle_48', engine_top_tag='Hotchkiss_V6_mle_50',
            engine_power_stock=420, engine_power_top=480, engine_xp=9800,
            gun_id=222, gun_tag='_75mm_SA49_EBR', gun_template='_75mm_SA49',
            gun_prim='Gun_01', gun_reload_s=5.8, gun_aim_s=1.45, gun_disp=0.37, gun_xp=12500,
        ),
    ),
    'F110_Lynx_6x6': WheeledSpec(
        tag='F110_Lynx_6x6', user_name='Panhard AML Lynx 6x6', tier=8,
        vehicle_id=243, chassis_id=213, turret_id=213, gun_id=213,
        gun_tag='_90mm_CN_90_F3_Lynx', gun_template='_90mm_F3',
        speed_fwd=80, speed_bwd=65, hull_hp=1040, turret_hp=260, armor_mm=30,
        reload_s=6.4, aim_s=1.3, disp=0.35, vision_m=250, price=2400000,
        tree_row=6, wheel_pairs=3, tex_stem='Lynx_6x6', icon_pad=0.73,
        next_unlock=('F100_Panhard_EBR_90', 155000),
        stock=StockSpec(
            chassis_id=223, chassis_xp=14000,
            engine_stock_id=225, engine_top_id=226,
            engine_stock_tag='Peugeot_PRV_V6_F2', engine_top_tag='Peugeot_PRV_V6_F3',
            engine_power_stock=520, engine_power_top=600, engine_xp=16500,
            gun_id=223, gun_tag='_75mm_SA50L_Lynx', gun_template='_75mm_SA49',
            gun_prim='Gun_03', gun_reload_s=5.4, gun_aim_s=1.4, gun_disp=0.36, gun_xp=19000,
        ),
    ),
    'F106_Panhard_EBR_75_Mle1954': WheeledSpec(
        tag='F106_Panhard_EBR_75_Mle1954', user_name='Panhard EBR 75 (FL 10)', tier=8,
        vehicle_id=244, chassis_id=216, turret_id=216, gun_id=216,
        gun_tag='_75mm_SA50_EBR', gun_template='_75mm_FD',
        speed_fwd=82, speed_bwd=65, hull_hp=1040, turret_hp=260, armor_mm=35,
        reload_s=13.0, aim_s=1.25, disp=0.34, vision_m=250, price=7500,
        tree_row=None, wheel_pairs=4, tex_stem='Panhard_EBR_75_Mle1954', premium=True, icon_pad=0.74,
        clip=(3, 30),
        custom_shells=(
            ShellOverride('_75mm_AP_EBR75', 304, 170, 185),
            ShellOverride('_75mm_APCR_EBR75', 305, 145, 235),
            ShellOverride('_75mm_HE_EBR75', 306, 210, 40, 40),
        ),
    ),
    'F100_Panhard_EBR_90': WheeledSpec(
        tag='F100_Panhard_EBR_90', user_name='Panhard EBR 90', tier=9,
        vehicle_id=245, chassis_id=214, turret_id=214, gun_id=214,
        gun_tag='_90mm_D_921_EBR', gun_template='_90mm_DCA_45A_F120',
        speed_fwd=85, speed_bwd=65, hull_hp=1160, turret_hp=290, armor_mm=40,
        reload_s=6.6, aim_s=1.3, disp=0.34, vision_m=252, price=3500000,
        tree_row=6, wheel_pairs=4, tex_stem='Panhard_EBR_90', icon_pad=0.73,
        next_unlock=('F108_Panhard_EBR_105', 245000),
        stock=StockSpec(
            chassis_id=224, chassis_xp=22000,
            engine_stock_id=227, engine_top_id=228,
            engine_stock_tag='Panhard_H_101', engine_top_tag='Panhard_12H_6000_63',
            engine_power_stock=620, engine_power_top=700, engine_xp=24000,
            gun_id=224, gun_tag='_90mm_CN_90_F3_EBR90', gun_template='_90mm_F3',
            gun_prim='Gun_01', gun_reload_s=7.1, gun_aim_s=1.45, gun_disp=0.36, gun_xp=32000,
        ),
    ),
    'F108_Panhard_EBR_105': WheeledSpec(
        tag='F108_Panhard_EBR_105', user_name='Panhard EBR 105', tier=10,
        vehicle_id=251, chassis_id=215, turret_id=215, gun_id=215,
        gun_tag='_105mm_D_1504_EBR', gun_template='_105mm_mle_F1',
        speed_fwd=90, speed_bwd=65, hull_hp=1280, turret_hp=320, armor_mm=40,
        reload_s=8.4, aim_s=1.3, disp=0.34, vision_m=255, price=6100000,
        tree_row=6, wheel_pairs=4, tex_stem='Panhard_EBR_105', icon_pad=0.75,
        custom_shells=(
            ShellOverride('_105mm_APCR_EBR105', 307, 330, 250),
            ShellOverride('_105mm_HEAT_EBR105', 308, 280, 295, 295),
            ShellOverride('_105mm_HE_EBR105', 309, 400, 53, 53),
        ),
    ),
}

def install_ebr_branch(packages_dir: Path, client_dir: Path, *, tanks: list[str] | None = None, render_icons: bool = True) -> list[dict]:
    packages_dir = Path(packages_dir)
    pool = PackagePool(packages_dir)
    try:
        selected = tanks or list(EBR_BRANCH_SPECS.keys())
        available = [
            t for t in selected
            if any(pool.exists(f'vehicles/french/{t}/normal/{lod}/Hull.primitives_processed') for lod in ('lod1', 'lod2', 'lod0', 'lod3', 'lod4'))
            and any(pool.exists(f'vehicles/french/{t}/normal/{lod}/Chassis.primitives_processed') for lod in ('lod1', 'lod2', 'lod0', 'lod3', 'lod4'))
        ]
    finally:
        pool.close()
    return [install_wheeled_vehicle(packages_dir, client_dir, EBR_BRANCH_SPECS[t], render_icons=render_icons) for t in available]


def install_ebr_105(packages_dir: Path, client_dir: Path, *, vehicle_id: int = 251) -> dict:
    spec = EBR_BRANCH_SPECS['F108_Panhard_EBR_105']
    if vehicle_id != spec.vehicle_id:
        spec = replace(spec, vehicle_id=vehicle_id)
    return install_wheeled_vehicle(packages_dir, client_dir, spec)
