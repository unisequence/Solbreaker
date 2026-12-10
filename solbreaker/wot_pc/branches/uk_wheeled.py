"""Declarative specs for the British wheeled medium tank branch (Concept No. 5 VI-X + GSOR 1010 FB)."""
from __future__ import annotations

from pathlib import Path

from ..bigworld import PackagePool
from ..pipeline import AltGunSpec, ShellOverride, StockSpec
from ..wheeled import WheeledSpec, install_wheeled_vehicle


def _uk_spec(**kwargs) -> WheeledSpec:
    return WheeledSpec(
        nation='uk',
        nation_dir='GB',
        wot_nation='british',
        vehicle_class='mediumTank',
        engine_template='Rolls_Royse_Meteor',
        default_engine='Rolls_Royse_Meteor_MkIVCV',
        radio='N19Mk3',
        emblem_default='britain_color',
        description='British wheeled medium tank (Solbreaker)',
        **kwargs,
    )


UK_WHEELED_BRANCH_SPECS: dict[str, WheeledSpec] = {
    'GB122_Staghound_Mk_III': _uk_spec(
        tag='GB122_Staghound_Mk_III', user_name='Staghound Mk. III', tier=6,
        vehicle_id=180, chassis_id=2011, turret_id=2011, gun_id=2011,
        gun_tag='_75mm_Gun_Mk_VB_Stag', gun_template='_75mm_Gun_Mk_V_A',
        speed_fwd=60, speed_bwd=30, hull_hp=760, turret_hp=190, armor_mm=35,
        reload_s=5.4, aim_s=1.4, disp=0.34, vision_m=245, price=930000,
        tree_row=7, wheel_pairs=2, tex_stem='Staghound_Mk_III', icon_pad=0.73,
        parent_unlock=('GB20_Crusader', 28500),
        next_unlock=('GB126_FSV_Scheme_A', 54000),
        stock=StockSpec(
            chassis_id=2021, chassis_xp=4800,
            engine_stock_id=1011, engine_top_id=1012,
            engine_stock_tag='GMC_270_x2_Stag', engine_top_tag='GMC_302_x2_Stag',
            engine_power_stock=360, engine_power_top=420, engine_xp=5400,
            gun_id=2021, gun_tag='QF_6_pdr_Mk_VM_Stag', gun_template='_75mm_Gun_Mk_VA',
            gun_prim='Gun_02', gun_reload_s=4.1, gun_aim_s=1.5, gun_disp=0.36, gun_xp=6900,
            turret_id=2021, turret_hp_stock=140, turret_vision_stock=235, turret_xp=5600,
        ),
    ),
    'GB126_FSV_Scheme_A': _uk_spec(
        tag='GB126_FSV_Scheme_A', user_name='FSV Scheme A', tier=7,
        vehicle_id=181, chassis_id=2012, turret_id=2012, gun_id=2012,
        gun_tag='_75mm_M6_FSV', gun_template='OQF_77mm_Gun_MkII',
        speed_fwd=65, speed_bwd=32, hull_hp=920, turret_hp=230, armor_mm=35,
        reload_s=5.6, aim_s=1.35, disp=0.33, vision_m=250, price=1480000,
        tree_row=7, wheel_pairs=3, tex_stem='FSV_Scheme_A', icon_pad=0.74,
        next_unlock=('GB125_Saladin', 95000),
        stock=StockSpec(
            chassis_id=2022, chassis_xp=8800,
            engine_stock_id=1013, engine_top_id=1014,
            engine_stock_tag='Rolls_Royce_B80P_FSV', engine_top_tag='Daimler_DQ450_FSV',
            engine_power_stock=440, engine_power_top=510, engine_xp=10200,
            gun_id=2022, gun_tag='_76mm_L5A3_FSV', gun_template='_75mm_Gun_Vickers_HV',
            gun_prim='Gun_06', gun_reload_s=5.9, gun_aim_s=1.45, gun_disp=0.35, gun_xp=13000,
            turret_id=2022, turret_hp_stock=180, turret_vision_stock=240, turret_xp=9800,
        ),
    ),
    'GB125_Saladin': _uk_spec(
        tag='GB125_Saladin', user_name='Saladin', tier=8,
        vehicle_id=182, chassis_id=2013, turret_id=2013, gun_id=2013,
        gun_tag='_90mm_Kenerga_Saladin', gun_template='OQF_77mm_Gun_MkII',
        speed_fwd=65, speed_bwd=32, hull_hp=1100, turret_hp=280, armor_mm=40,
        reload_s=6.8, aim_s=1.35, disp=0.33, vision_m=255, price=2450000,
        tree_row=7, wheel_pairs=3, tex_stem='Saladin', icon_pad=0.96,
        next_unlock=('GB123_GSOR_1006_v7', 158000),
        custom_shells=(
            ShellOverride('_90mm_AP_Saladin', 401, 250, 185),
            ShellOverride('_90mm_APCR_Saladin', 402, 215, 235),
            ShellOverride('_90mm_HE_Saladin', 403, 310, 45, 45),
        ),
        stock=StockSpec(
            chassis_id=2023, chassis_xp=15500,
            engine_stock_id=1015, engine_top_id=1016,
            engine_stock_tag='Rolls_Royce_B80_Sal', engine_top_tag='Rolls_Royce_B81_Sal',
            engine_power_stock=500, engine_power_top=570, engine_xp=17500,
            gun_id=2023, gun_tag='_76mm_L5A3_Saladin', gun_template='OQF_77mm_Gun_MkII',
            gun_prim='Gun_04', gun_reload_s=5.6, gun_aim_s=1.45, gun_disp=0.35, gun_xp=21000,
            turret_id=2023, turret_hp_stock=220, turret_vision_stock=245, turret_xp=16800,
        ),
    ),
    'GB121_GSOR_1010_FB': _uk_spec(
        tag='GB121_GSOR_1010_FB', user_name='GSOR 1010 FB', tier=8,
        vehicle_id=183, chassis_id=2014, turret_id=2014, gun_id=2014,
        gun_tag='_105mm_HV_GSOR1010', gun_template='_105mm_Gun_L7',
        speed_fwd=65, speed_bwd=32, hull_hp=1120, turret_hp=280, armor_mm=40,
        reload_s=9.2, aim_s=1.3, disp=0.32, vision_m=255, price=7500,
        tree_row=None, wheel_pairs=3, tex_stem='GSOR_1010_FB', premium=True, icon_pad=0.78,
        custom_shells=(
            ShellOverride('_105mm_APCR_GSOR1010', 404, 330, 210),
            ShellOverride('_105mm_HEAT_GSOR1010', 405, 280, 265, 265),
            ShellOverride('_105mm_HE_GSOR1010', 406, 410, 55, 55),
        ),
    ),
    'GB123_GSOR_1006_v7': _uk_spec(
        tag='GB123_GSOR_1006_v7', user_name='GSOR 1006/7', tier=9,
        vehicle_id=184, chassis_id=2015, turret_id=2015, gun_id=2015,
        gun_tag='_105mm_MV_GSOR1006', gun_template='_105mm_Gun_L7',
        speed_fwd=65, speed_bwd=32, hull_hp=1280, turret_hp=320, armor_mm=45,
        reload_s=7.9, aim_s=1.25, disp=0.31, vision_m=260, price=3550000,
        tree_row=7, wheel_pairs=3, tex_stem='GSOR_1006_v7', icon_pad=0.75,
        next_unlock=('GB120_Concept_No_5', 250000),
        stock=StockSpec(
            chassis_id=2024, chassis_xp=24000,
            engine_stock_id=1017, engine_top_id=1018,
            engine_stock_tag='Rolls_Royce_K60_GSOR', engine_top_tag='Rolls_Royce_K60_Mk2_GSOR',
            engine_power_stock=580, engine_power_top=660, engine_xp=28000,
            gun_id=2024, gun_tag='_90mm_Kenerga_GSOR1006', gun_template='OQF_77mm_Gun_MkII',
            gun_prim='Gun_03', gun_reload_s=6.4, gun_aim_s=1.35, gun_disp=0.33, gun_xp=34000,
            turret_id=2024, turret_hp_stock=260, turret_vision_stock=250, turret_xp=26500,
        ),
    ),
    'GB120_Concept_No_5': _uk_spec(
        tag='GB120_Concept_No_5', user_name='Concept No. 5', tier=10,
        vehicle_id=185, chassis_id=2016, turret_id=2016, gun_id=2016,
        gun_tag='_110mm_MV_Concept5', gun_template='_105mm_Gun_L7',
        speed_fwd=65, speed_bwd=32, hull_hp=1480, turret_hp=370, armor_mm=50,
        reload_s=7.4, aim_s=1.2, disp=0.29, vision_m=265, price=6100000,
        tree_row=7, wheel_pairs=3, tex_stem='Concept_No_5', icon_pad=0.84,
        custom_shells=(
            ShellOverride('_110mm_AP_Concept5', 407, 360, 255),
            ShellOverride('_110mm_HEAT_Concept5', 408, 300, 305, 305),
            ShellOverride('_110mm_HE_Concept5', 409, 440, 65, 65),
        ),
        alt_gun=AltGunSpec(
            gun_id=2017,
            gun_tag='_110mm_MV_Concept5_HESH',
            gun_template='_105mm_Gun_L7B',
            reload_s=7.8, aim_s=1.2, disp=0.29, unlock_xp=100,
            custom_shells=(
                ShellOverride('_110mm_AP_Concept5_B', 410, 360, 255),
                ShellOverride('_110mm_HESH_Concept5_B', 411, 440, 210, 210),
                ShellOverride('_110mm_HE_Concept5_B', 412, 440, 65, 65),
            ),
        ),
    ),
}


def install_uk_wheeled_branch(packages_dir: Path, client_dir: Path, *, tanks: list[str] | None = None, render_icons: bool = True) -> list[dict]:
    packages_dir = Path(packages_dir)
    pool = PackagePool(packages_dir)
    try:
        selected = tanks or list(UK_WHEELED_BRANCH_SPECS.keys())
        available = [
            t for t in selected
            if any(pool.exists(f'vehicles/british/{t}/normal/{lod}/Hull.primitives_processed') for lod in ('lod1', 'lod2', 'lod0', 'lod3', 'lod4'))
            and any(pool.exists(f'vehicles/british/{t}/normal/{lod}/Chassis.primitives_processed') for lod in ('lod1', 'lod2', 'lod0', 'lod3', 'lod4'))
        ]
    finally:
        pool.close()
    res = [install_wheeled_vehicle(packages_dir, client_dir, UK_WHEELED_BRANCH_SPECS[t], render_icons=render_icons) for t in available]
    from ..blitz_xml import register_tech_tree_entries
    tree_pos = {t: (UK_WHEELED_BRANCH_SPECS[t].tier, UK_WHEELED_BRANCH_SPECS[t].tree_row) for t in available if UK_WHEELED_BRANCH_SPECS[t].tree_row is not None}
    if tree_pos:
        register_tech_tree_entries(client_dir, 'uk', tree_pos, shift_if_occupied=True)
    return res
