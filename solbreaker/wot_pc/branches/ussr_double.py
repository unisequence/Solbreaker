"""Declarative specs for the Soviet double-barrel heavy tank branch (IS-2-II, IS-3-II, ST-II)."""
from __future__ import annotations

from pathlib import Path

from ..pipeline import StockSpec
from ..tracked import TrackedSpec, install_tracked_vehicle


USSR_DOUBLE_BRANCH_SPECS: dict[str, TrackedSpec] = {
    'R170_IS_2_II': TrackedSpec(
        tag='R170_IS_2_II', user_name='IS-2-II', user_name_ru='ИС-2-II', tier=8,
        vehicle_id=222, chassis_id=2014, turret_id=2014, gun_id=2014,
        gun_tag='_100mm_S_34D_IS2II', gun_template='_100mm_D54_obr_45',
        speed_fwd=38, speed_bwd=15, hull_hp=1360, turret_hp=340, armor_mm=120,
        reload_s=18.0, aim_s=2.3, disp=0.37, vision_m=240, price=2550000,
        tree_row=8, tex_stem='IS_2_II', icon_pad=0.82,
        parent_unlock=('KV-3', 82000),
        next_unlock=('R171_IS_3_II', 165000),
        rotation_speed=30, turret_rotation_speed=26,
        clip=(2, 18), pump_reloads=(9.5, 8.5), double_barrel=True,
        stock=StockSpec(
            chassis_id=2023, chassis_xp=15000,
            engine_stock_id=1015, engine_top_id=1016,
            engine_stock_tag='V_12_5M1_IS2II', engine_top_tag='V_12_6M1_IS2II',
            engine_power_stock=650, engine_power_top=750, engine_xp=18000,
            gun_id=2023, gun_tag='_85mm_D_5TD_IS2II', gun_template='_85mm_D5S-85BM',
            gun_prim='Gun_03', gun_reload_s=13.5, gun_aim_s=2.4, gun_disp=0.38, gun_xp=21000,
            turret_id=2023, turret_hp_stock=240, turret_vision_stock=230, turret_xp=16000,
            gun_clip=(2, 20), gun_pump_reloads=(7.0, 6.5),
        ),
        description='Soviet twin-barrel heavy tank (Solbreaker)',
        description_ru='Советский двуствольный тяжёлый танк VIII уровня.',
    ),
    'R171_IS_3_II': TrackedSpec(
        tag='R171_IS_3_II', user_name='IS-3-II', user_name_ru='ИС-3-II', tier=9,
        vehicle_id=223, chassis_id=2015, turret_id=2015, gun_id=2015,
        gun_tag='_122mm_BL_9D_IS3II', gun_template='_122mm_BL-13-1',
        speed_fwd=38, speed_bwd=15, hull_hp=1680, turret_hp=420, armor_mm=130,
        reload_s=23.0, aim_s=2.4, disp=0.38, vision_m=245, price=3600000,
        tree_row=8, tex_stem='IS_3_II', icon_pad=0.82,
        next_unlock=('R169_ST_II', 260000),
        rotation_speed=28, turret_rotation_speed=25,
        clip=(2, 16), pump_reloads=(12.0, 11.0), double_barrel=True,
        stock=StockSpec(
            chassis_id=2024, chassis_xp=24500,
            engine_stock_id=1017, engine_top_id=1018,
            engine_stock_tag='V_12_5M_IS3II', engine_top_tag='V_12_6M_IS3II',
            engine_power_stock=630, engine_power_top=710, engine_xp=29000,
            gun_id=2024, gun_tag='_100mm_S_34D_IS3II', gun_template='_100mm_D54_obr_45',
            gun_prim='Gun_04', gun_reload_s=17.5, gun_aim_s=2.4, gun_disp=0.38, gun_xp=45000,
            turret_id=2024, turret_hp_stock=320, turret_vision_stock=235, turret_xp=27000,
            gun_clip=(2, 18), gun_pump_reloads=(9.0, 8.5),
        ),
        description='Soviet twin-barrel heavy tank (Solbreaker)',
        description_ru='Советский двуствольный тяжёлый танк IX уровня.',
    ),
    'R169_ST_II': TrackedSpec(
        tag='R169_ST_II', user_name='ST-II', user_name_ru='СТ-II', tier=10,
        vehicle_id=224, chassis_id=2016, turret_id=2016, gun_id=2016,
        gun_tag='_122mm_M62_T2D_STII', gun_template='_122mm_M62-T2',
        default_engine='V-64',
        speed_fwd=40, speed_bwd=15, hull_hp=2000, turret_hp=500, armor_mm=150,
        reload_s=24.0, aim_s=2.4, disp=0.38, vision_m=250, price=6100000,
        tree_row=8, tex_stem='ST_II', icon_pad=None,
        rotation_speed=28, turret_rotation_speed=24,
        clip=(2, 15), pump_reloads=(12.5, 11.5), double_barrel=True,
        description='Soviet twin-barrel heavy tank (Solbreaker)',
        description_ru='Советский двуствольный тяжёлый танк X уровня.',
    ),
}


def install_ussr_double_branch(
    packages_dir: Path,
    client_dir: Path,
    *,
    tanks: list[str] | None = None,
    render_icons: bool = True,
) -> list[dict]:
    packages_dir = Path(packages_dir)
    selected = tanks or list(USSR_DOUBLE_BRANCH_SPECS.keys())
    return [
        install_tracked_vehicle(packages_dir, client_dir, USSR_DOUBLE_BRANCH_SPECS[t], render_icons=render_icons)
        for t in selected
    ]
