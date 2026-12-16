"""Swedish tank destroyer branch (Ikv 65 II -> Strv 103B) imported from WoT PC packages."""
from pathlib import Path

from ..pipeline import ShellOverride, StockSpec
from ..tracked import TrackedSpec, install_tracked_vehicle

_COMMON = dict(
    nation='european', nation_dir='European', wot_nation='sweden', wot_xml_nation='sweden',
    subnation='sweden', fit_track_chains=True, vehicle_class='AT-SPG',
    engine_template='_Scania_DS14', radio='Ra_421', emblem_default='germany_cross',
    fallback_track_prefix='', combat_roles=('sniper', 'sniper'),
)


def _shells(gun, start_id, caliber_mm, ap, apcr, he, *, damage_devices=None):
    return tuple(
        ShellOverride(f'{gun}_{kind}', start_id + offset, damage, near, far,
                      caliber_mm=caliber_mm, damage_devices=damage_devices)
        for offset, (kind, (damage, near, far)) in enumerate(
            zip(('AP', 'APCR', 'HE'), (ap, apcr, he)))
    )


SWEDEN_TD_BRANCH_SPECS = {
    'S08_Ikv_65_Alt_2': TrackedSpec(
        **_COMMON, tag='S08_Ikv_65_Alt_2', user_name='Ikv 65 Alt II', tier=6,
        vehicle_id=240, chassis_id=2040, turret_id=2040, gun_id=2040,
        gun_tag='_90mm_Bofors_L_53_65', gun_template='_90mm_Cannone_da_Rh',
        gun_effects='wpn_shot_main', max_ammo=40,
        custom_shells=_shells('_90mm_Bofors_L_53_65', 530, 90,
                              (225, 180, 165), (190, 220, 200), (270, 45, 45),
                              damage_devices=122),
        speed_fwd=60, speed_bwd=20, hull_hp=650, turret_hp=150, armor_mm=20,
        reload_s=7.2, aim_s=1.8, disp=0.33, vision_m=240, price=910000,
        tree_row=5, tex_stem='Ikv_65_Alt_2', icon_pad=0.72,
        pitch_limits=(-10.0, 12.0), yaw_limits=(-12.0, 12.0), flip_chassis=True,
        module_names={
            'Chassis_S08_Ikv_65_Alt_2': 'Ikv 65 Alt II m/66',
            'Chassis_S08_Ikv_65_Alt_2_stock': 'Ikv 65 Alt II m/65',
            'Turret_1_S08_Ikv_65_Alt_2': 'Ikv 65 Alt II',
            '_90mm_Bofors_L_53_65': '9 cm kan m/F L/53',
            '_90mm_Bofors_L_43': '9 cm Bofors L/43',
            'Volvo_TD_70_A': 'Volvo TD 70 A', 'GM_6V_53': 'GM 6V-53',
            'Ra_421': 'Ra 421',
        },
        parent_unlock=('S02_StrvM42', 32000), next_unlock=('S06_Ikv_90_Typ_B_Bofors', 55000),
        rotation_speed=36, turret_rotation_speed=26,
        stock=StockSpec(
            chassis_id=2041, chassis_xp=4800,
            engine_stock_id=2040, engine_top_id=2041,
            engine_stock_tag='Volvo_TD_70_A', engine_top_tag='GM_6V_53',
            engine_power_stock=250, engine_power_top=300, engine_xp=5200,
            gun_id=2041, gun_tag='_90mm_Bofors_L_43', gun_template='_90mm_Cannone_da_Rh',
            gun_prim='Gun_01', gun_reload_s=7.8, gun_aim_s=2.0, gun_disp=0.35, gun_xp=9800,
            gun_max_ammo=40,
            custom_shells=_shells('_90mm_Bofors_L_43', 533, 90,
                                  (200, 155, 142), (170, 195, 178), (250, 45, 45),
                                  damage_devices=115),
        ),
        description='Agile Swedish Tier VI tank destroyer with strong gun depression.',
        description_ru='Подвижная шведская ПТ-САУ VI уровня с комфортными углами склонения орудия.',
    ),
    'S06_Ikv_90_Typ_B_Bofors': TrackedSpec(
        **_COMMON, tag='S06_Ikv_90_Typ_B_Bofors', user_name='Ikv 90 Typ B', tier=7,
        vehicle_id=241, chassis_id=2042, turret_id=2042, gun_id=2042,
        gun_tag='_90mm_kan_m_F_90', gun_template='_90mm_Cannone_da_Rh',
        gun_effects='wpn_shot_main', max_ammo=48,
        custom_shells=_shells('_90mm_kan_m_F_90', 536, 90,
                              (240, 202, 188), (200, 248, 228), (300, 45, 45),
                              damage_devices=122),
        speed_fwd=65, speed_bwd=20, hull_hp=860, turret_hp=190, armor_mm=20,
        reload_s=6.5, aim_s=1.8, disp=0.31, vision_m=245, price=1410000,
        tree_row=5, tex_stem='Ikv_90_Typ_B_Bofors', icon_pad=0.68,
        pitch_limits=(-10.0, 12.0), yaw_limits=(-12.0, 12.0), flip_chassis=True,
        module_names={
            'Chassis_S06_Ikv_90_Typ_B_Bofors': 'Ikv 90 Typ B2',
            'Chassis_S06_Ikv_90_Typ_B_Bofors_stock': 'Ikv 90 Typ B1',
            'Turret_1_S06_Ikv_90_Typ_B_Bofors': 'Ikv 90 Typ B',
            '_90mm_kan_m_F_90': '9 cm kan m/F',
            '_90mm_Bofors_L_53': '9 cm Bofors L/53',
            'Volvo_TD_100_A': 'Volvo TD 100 A', 'Volvo_THD_100_B': 'Volvo THD 100 B',
            'Ra_421': 'Ra 421',
        },
        next_unlock=('S21_UDES_03', 98000),
        rotation_speed=38, turret_rotation_speed=26,
        stock=StockSpec(
            chassis_id=2043, chassis_xp=8400,
            engine_stock_id=2042, engine_top_id=2043,
            engine_stock_tag='Volvo_TD_100_A', engine_top_tag='Volvo_THD_100_B',
            engine_power_stock=330, engine_power_top=370, engine_xp=9200,
            gun_id=2043, gun_tag='_90mm_Bofors_L_53', gun_template='_90mm_Cannone_da_Rh',
            gun_prim='Gun_01', gun_reload_s=7.0, gun_aim_s=2.0, gun_disp=0.34, gun_xp=16200,
            gun_max_ammo=48,
            custom_shells=_shells('_90mm_Bofors_L_53', 539, 90,
                                  (225, 180, 165), (190, 220, 200), (270, 45, 45),
                                  damage_devices=122),
        ),
        description='Fast, stealthy Swedish Tier VII tank destroyer.',
        description_ru='Быстрая и незаметная шведская ПТ-САУ VII уровня.',
    ),
    'S21_UDES_03': TrackedSpec(
        **_COMMON, tag='S21_UDES_03', user_name='UDES 03', tier=8,
        vehicle_id=242, chassis_id=2044, turret_id=2044, gun_id=2044,
        gun_tag='_105mm_kan_UDES_03', gun_template='_105mm_Cannone_da_Rh_V1',
        gun_effects='wpn_shot_main', max_ammo=40,
        custom_shells=_shells('_105mm_kan_UDES_03', 542, 105,
                              (350, 268, 252), (300, 315, 295), (420, 53, 53),
                              damage_devices=150),
        speed_fwd=70, speed_bwd=50, hull_hp=1020, turret_hp=230, armor_mm=30,
        reload_s=8.8, aim_s=1.7, disp=0.28, vision_m=250, price=2580000,
        tree_row=5, tex_stem='UDES_03', icon_pad=0.68,
        hydropneumatic_pitch=(-14.0, 14.0), pitch_limits=(-0.5, 2.5), yaw_limits=(0.0, 0.0), flip_chassis=True,
        module_names={
            'Chassis_S21_UDES_03': 'UDES 03 m/72',
            'Chassis_S21_UDES_03_stock': 'UDES 03 m/70',
            'Turret_1_S21_UDES_03': 'UDES 03',
            '_105mm_kan_UDES_03': '10,5 cm kan UDES 03',
            '_90mm_kan_m_F': '9 cm kan m/F',
            'Saab_Scania_DS14': 'Saab-Scania DS14', 'Leyland_L60': 'Leyland L60',
            'Ra_421': 'Ra 421',
        },
        next_unlock=('S10_Strv_103_0_Series', 155000),
        rotation_speed=42, turret_rotation_speed=30,
        stock=StockSpec(
            chassis_id=2045, chassis_xp=15200,
            engine_stock_id=2044, engine_top_id=2045,
            engine_stock_tag='Saab_Scania_DS14', engine_top_tag='Leyland_L60',
            engine_power_stock=450, engine_power_top=500, engine_xp=17400,
            gun_id=2045, gun_tag='_90mm_kan_m_F', gun_template='_90mm_Cannone_da_Rh',
            gun_prim='Gun_01', gun_reload_s=6.2, gun_aim_s=1.8, gun_disp=0.30, gun_xp=26500,
            gun_max_ammo=48,
            custom_shells=_shells('_90mm_kan_m_F', 545, 90,
                                  (240, 212, 198), (200, 258, 238), (300, 45, 45),
                                  damage_devices=122),
        ),
        description='Ultra-fast Swedish sniper TD with automatic hydropneumatic suspension.',
        description_ru='Сверхбыстрая шведская снайперская ПТ-САУ с автоматической гидропневматической подвеской.',
    ),
    'S10_Strv_103_0_Series': TrackedSpec(
        **_COMMON, tag='S10_Strv_103_0_Series', user_name='Strv 103-0', tier=9,
        vehicle_id=243, chassis_id=2046, turret_id=2046, gun_id=2046,
        gun_tag='_105mm_kan_strv_103_L_62_103_0', gun_template='_105mm_Cannone_da_Rh_V1',
        gun_effects='wpn_shot_main', max_ammo=50,
        custom_shells=_shells('_105mm_kan_strv_103_L_62_103_0', 548, 105,
                              (360, 288, 272), (310, 335, 315), (440, 53, 53),
                              damage_devices=150),
        speed_fwd=50, speed_bwd=45, hull_hp=1280, turret_hp=270, armor_mm=50,
        reload_s=7.2, aim_s=1.5, disp=0.27, vision_m=255, price=3550000,
        tree_row=5, tex_stem='Strv_103_0_Series', icon_pad=0.68,
        hydropneumatic_pitch=(-11.0, 11.0), pitch_limits=(-0.5, 2.5), yaw_limits=(0.0, 0.0), flip_chassis=True,
        module_names={
            'Chassis_S10_Strv_103_0_Series': 'Strv 103-0 Serie 2',
            'Chassis_S10_Strv_103_0_Series_stock': 'Strv 103-0 Serie 1',
            'Turret_1_S10_Strv_103_0_Series': 'Strv 103-0',
            '_105mm_kan_strv_103_L_62_103_0': '10,5 cm kan strv 103 L/62',
            '_105mm_kan_strv_103_L_51': '10,5 cm kan strv 103 L/51',
            'Motoraggregat_1S': 'Motoraggregat 1S', 'Motoraggregat_3': 'Motoraggregat 3',
            'Ra_421': 'Ra 421',
        },
        next_unlock=('S11_Strv_103B', 240000),
        rotation_speed=44, turret_rotation_speed=32,
        stock=StockSpec(
            chassis_id=2047, chassis_xp=23500,
            engine_stock_id=2046, engine_top_id=2047,
            engine_stock_tag='Motoraggregat_1S', engine_top_tag='Motoraggregat_3',
            engine_power_stock=540, engine_power_top=600, engine_xp=25000,
            gun_id=2047, gun_tag='_105mm_kan_strv_103_L_51', gun_template='_105mm_Cannone_da_Rh_V1',
            gun_prim='Gun_01', gun_reload_s=7.8, gun_aim_s=1.7, gun_disp=0.29, gun_xp=42000,
            gun_max_ammo=50,
            custom_shells=_shells('_105mm_kan_strv_103_L_51', 551, 105,
                                  (350, 268, 252), (300, 315, 295), (420, 53, 53),
                                  damage_devices=150),
        ),
        description='Low-profile sloped Swedish TD with automatic hydropneumatic suspension.',
        description_ru='Низкопрофильная шведская ПТ-САУ с рикошетной бронёй и авто-гидропневматикой.',
    ),
    'S11_Strv_103B': TrackedSpec(
        **_COMMON, tag='S11_Strv_103B', user_name='Strv 103B', tier=10,
        vehicle_id=244, chassis_id=2048, turret_id=2048, gun_id=2048,
        gun_tag='_105mm_kan_strv_103_L_62', gun_template='_105mm_Cannone_da_Rh_V1',
        gun_effects='wpn_shot_main', max_ammo=50,
        custom_shells=_shells('_105mm_kan_strv_103_L_62', 554, 105,
                              (370, 308, 292), (320, 355, 335), (460, 53, 53),
                              damage_devices=150),
        speed_fwd=50, speed_bwd=45, hull_hp=1520, turret_hp=330, armor_mm=50,
        reload_s=6.2, aim_s=1.4, disp=0.25, vision_m=260, price=6100000,
        tree_row=5, tex_stem='Strv_103B', icon_pad=0.68,
        hydropneumatic_pitch=(-11.0, 11.0), pitch_limits=(-0.5, 2.5), yaw_limits=(0.0, 0.0), flip_chassis=True,
        module_names={
            'Chassis_S11_Strv_103B': 'Strv 103B',
            'Turret_1_S11_Strv_103B': 'Strv 103B',
            '_105mm_kan_strv_103_L_62': '10,5 cm kan strv 103 L/62',
            'Motoraggregat_9': 'Motoraggregat 9',
            'Ra_421': 'Ra 421',
        },
        default_engine='Motoraggregat_9', default_engine_id=2048, default_engine_power=730,
        rotation_speed=48, turret_rotation_speed=36,
        description='Swedish Tier X turretless sniper with extreme DPM and automatic hydropneumatic suspension.',
        description_ru='Шведская ПТ-САУ X уровня с высокой скорострельностью и авто-гидропневматикой.',
    ),
}


def install_sweden_td_branch(
    packages_dir: Path, client_dir: Path, *,
    tanks: list[str] | None = None, render_icons: bool = True,
) -> list[dict]:
    selected = (
        [SWEDEN_TD_BRANCH_SPECS[tag] for tag in tanks]
        if tanks is not None
        else list(SWEDEN_TD_BRANCH_SPECS.values())
    )
    return [
        install_tracked_vehicle(packages_dir, client_dir, spec, render_icons=render_icons)
        for spec in selected
    ]
