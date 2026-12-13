"""Czechoslovak light tanks imported from locally installed WoT PC packages."""
from pathlib import Path

from ... import dvpl
from ...autocannon import HEAT_PER_ROUND, ROUND_INTERVAL
from ...connection import atomic_write
from ..pipeline import ShellOverride, StockSpec
from ..sc2_patcher import break_track_visuals
from ..tracked import TrackedSpec, install_tracked_vehicle
from ..wwise_patcher import install_autocannon_wwise_audio, install_czech_track_audio

_AUTOCANNON = dict(gun_template='_57mm_pvkan_m_43', gun_effects='wpn_shot_auto')
_AUTOCANNON_RPM = round(60 / ROUND_INTERVAL)
_COMMON = dict(
    nation='european', nation_dir='European', wot_nation='czech', wot_xml_nation='czech',
    subnation='czech', fit_track_chains=True, vehicle_class='lightTank', engine_template='Skoda_V16_diesel_660',
    radio='Radiostanice_R_113', emblem_default='germany_cross',
    fallback_track_prefix='', combat_roles=('scout', 'vampire'),
)


def _shells(gun, start_id, caliber_mm, ap, apcr, he, *, damage_devices=None):
    return tuple(
        ShellOverride(f'{gun}_{kind}', start_id + offset, damage, near, far,
                      caliber_mm=caliber_mm, damage_devices=damage_devices)
        for offset, (kind, (damage, near, far)) in enumerate(
            zip(('AP', 'APCR', 'HE'), (ap, apcr, he)))
    )


CZECH_LT_BRANCH_SPECS = {
    'Cz23_Skoda_T_17': TrackedSpec(
        **_COMMON, tag='Cz23_Skoda_T_17', user_name='Škoda T 17', tier=7,
        vehicle_id=230, chassis_id=2030, turret_id=2030, gun_id=2030,
        gun_tag='_75mm_Skoda_A26', gun_template='_75mm_Skoda_A18',
        gun_effects='wpn_shot_mid_mb', clip=(5, 45), max_ammo=80,
        custom_shells=_shells('_75mm_Skoda_A26', 500, 75,
                              (115, 155, 138), (100, 208, 189), (150, 38, 38),
                              damage_devices=45),
        speed_fwd=60, speed_bwd=20, hull_hp=960, turret_hp=240, armor_mm=30,
        reload_s=12., aim_s=2., disp=.40, vision_m=230, price=1441300,
        tree_row=11, tex_stem='Skoda_T_17', icon_pad=0.91, recoil_mask_depth=0.61,
        detailed_tracks=True,
        module_names={
            'Chassis_Cz23_Skoda_T_17': 'Škoda T 17 druhý model',
            'Chassis_Cz23_Skoda_T_17_stock': 'Škoda T 17 první model',
            'Turret_1_Cz23_Skoda_T_17': 'Škoda T 17 druhý model',
            'Turret_1_Cz23_Skoda_T_17_stock': 'Škoda T 17 první model',
            '_75mm_Skoda_A26': '75 mm Škoda A26', '_6_6_cm_Pak_5_800': '6,6 cm Pak 5/800',
            'Skoda_V8_diesel': 'Škoda V8 diesel', 'Skoda_V8_turbodiesel': 'Škoda V8 turbodiesel',
            'Radiostanice_R_113': 'Radiostanice 9RM',
        },
        parent_unlock=('Cz08_T-25', 48000), next_unlock=('Cz24_Vz_64_Blesk', 98000),
        rotation_speed=47, turret_rotation_speed=45,
        stock=StockSpec(
            chassis_id=2031, chassis_xp=6100,
            engine_stock_id=2030, engine_top_id=2031,
            engine_stock_tag='Skoda_V8_diesel', engine_top_tag='Skoda_V8_turbodiesel',
            engine_power_stock=480, engine_power_top=520, engine_xp=7600,
            gun_id=2031, gun_tag='_6_6_cm_Pak_5_800', gun_template='_75mm_Skoda_A18',
            gun_prim='Gun_04', gun_reload_s=12., gun_aim_s=1.9, gun_disp=.39, gun_xp=13800,
            turret_id=2031, turret_hp_stock=190, turret_vision_stock=220, turret_xp=9700,
            gun_clip=(5, 45), gun_max_ammo=100,
            custom_shells=_shells('_6_6_cm_Pak_5_800', 503, 66,
                                  (100, 139, 127), (85, 189, 170), (120, 33, 33),
                                  damage_devices=38),
        ),
        description='Czechoslovak light tank with a five-round magazine.',
        description_ru='Чехословацкий лёгкий танк с кассетой на пять снарядов.',
    ),
    'Cz24_Vz_64_Blesk': TrackedSpec(
        **_COMMON, **_AUTOCANNON, tag='Cz24_Vz_64_Blesk', user_name='Vz. 64 Blesk', tier=8,
        vehicle_id=231, chassis_id=2032, turret_id=2032, gun_id=2032,
        gun_tag='_37_mm_automaticky_dvojkanon', clip=(32, _AUTOCANNON_RPM), max_ammo=160,
        custom_shells=_shells('_37_mm_automaticky_dvojkanon', 506, 37,
                              (20, 163, 152), (16, 217, 195), (32, 37, 37),
                              damage_devices=10),
        speed_fwd=60, speed_bwd=23, hull_hp=1120, turret_hp=280, armor_mm=20,
        reload_s=17., aim_s=2.4, disp=.42, vision_m=240, price=2614000,
        tree_row=11, tex_stem='Vz_64_Blesk', icon_pad=0.94, recoil_mask_depth=0.37, next_unlock=('Cz28_LPT_67_Selma', 151000),
        module_names={
            'Chassis_Cz24_Vz_64_Blesk': 'Vz. 64 Blesk druhý model',
            'Chassis_Cz24_Vz_64_Blesk_stock': 'Vz. 64 Blesk první model',
            'Turret_1_Cz24_Vz_64_Blesk': 'Vz. 64 Blesk druhý model',
            'Turret_1_Cz24_Vz_64_Blesk_stock': 'Vz. 64 Blesk první model',
            '_37_mm_automaticky_dvojkanon': '37 mm automatický dvojkanón',
            '_30_mm_protiletadlovy_dvojkanon_vz_53': '30 mm protiletadlový dvojkanón vz. 53',
            'UTD_20_64': 'UTD-20-64', 'UTD_20_64B': 'UTD-20-64B', 'Radiostanice_R_113': 'Radiostanice R-123',
        },
        rotation_speed=50, turret_rotation_speed=50,
        stock=StockSpec(
            chassis_id=2033, chassis_xp=13100,
            engine_stock_id=2032, engine_top_id=2033,
            engine_stock_tag='UTD_20_64', engine_top_tag='UTD_20_64B',
            engine_power_stock=460, engine_power_top=500, engine_xp=15900,
            gun_id=2033, gun_tag='_30_mm_protiletadlovy_dvojkanon_vz_53',
            gun_template='_57mm_pvkan_m_43', gun_prim='Gun_03',
            gun_reload_s=16., gun_aim_s=2.5, gun_disp=.43, gun_xp=20100,
            turret_id=2033, turret_hp_stock=230, turret_vision_stock=230, turret_xp=16500,
            gun_clip=(36, _AUTOCANNON_RPM), gun_max_ammo=180,
            custom_shells=_shells('_30_mm_protiletadlovy_dvojkanon_vz_53', 509, 30,
                                  (16, 151, 136), (13, 199, 176), (26, 30, 30),
                                  damage_devices=8),
        ),
        description='Czechoslovak light tank with a 37 mm autocannon.',
        description_ru='Чехословацкий лёгкий танк с 37-мм автоматической пушкой.',
    ),
    'Cz28_LPT_67_Selma': TrackedSpec(
        **_COMMON, **_AUTOCANNON, tag='Cz28_LPT_67_Selma', user_name='LPT-67 Šelma', tier=9,
        vehicle_id=232, chassis_id=2034, turret_id=2034, gun_id=2034,
        gun_tag='_57_mm_automaticky_dvojkanon_535S', clip=(30, _AUTOCANNON_RPM), max_ammo=150,
        custom_shells=_shells('_57_mm_automaticky_dvojkanon_535S', 512, 57,
                              (27, 186, 172), (22, 239, 218), (44, 50, 50),
                              damage_devices=14),
        speed_fwd=65, speed_bwd=25, hull_hp=1280, turret_hp=320, armor_mm=30,
        reload_s=18., aim_s=2., disp=.40, vision_m=245, price=3592000,
        tree_row=11, tex_stem='LPT_67_Selma', icon_pad=0.88, recoil_mask_depth=0.42, next_unlock=('Cz34_Vz_71_Tesak', 231000),
        module_names={
            'Chassis_Cz28_LPT_67_Selma': 'LPT-67 Šelma druhý model',
            'Chassis_Cz28_LPT_67_Selma_stock': 'LPT-67 Šelma první model',
            'Turret_1_Cz28_LPT_67_Selma': 'LPT-67 Šelma druhý model',
            'Turret_1_Cz28_LPT_67_Selma_stock': 'LPT-67 Šelma první model',
            '_57_mm_automaticky_dvojkanon_535S': '57 mm automatický dvojkanón 535Š',
            '_50_mm_protiletadlovy_dvojkanon_ZK_500': '50 mm protiletadlový dvojkanón ZK 500',
            'DG_TK_61': 'DG-TK-61', 'DG_TK_62': 'DG-TK-62', 'Radiostanice_R_113': 'Radiostanice R-123',
        },
        rotation_speed=53, turret_rotation_speed=55,
        stock=StockSpec(
            chassis_id=2035, chassis_xp=22700,
            engine_stock_id=2034, engine_top_id=2035,
            engine_stock_tag='DG_TK_61', engine_top_tag='DG_TK_62',
            engine_power_stock=650, engine_power_top=700, engine_xp=22300,
            gun_id=2035, gun_tag='_50_mm_protiletadlovy_dvojkanon_ZK_500',
            gun_template='_57mm_pvkan_m_43', gun_prim='Gun_05',
            gun_reload_s=17., gun_aim_s=2.2, gun_disp=.42, gun_xp=39000,
            turret_id=2035, turret_hp_stock=270, turret_vision_stock=235, turret_xp=20100,
            gun_clip=(32, _AUTOCANNON_RPM), gun_max_ammo=160,
            custom_shells=_shells('_50_mm_protiletadlovy_dvojkanon_ZK_500', 515, 50,
                                  (23, 173, 162), (19, 222, 198), (36, 50, 50),
                                  damage_devices=12),
        ),
        description='Czechoslovak light tank with a 57 mm autocannon.',
        description_ru='Чехословацкий лёгкий танк с 57-мм автоматической пушкой.',
    ),
    'Cz34_Vz_71_Tesak': TrackedSpec(
        **_COMMON, **_AUTOCANNON, tag='Cz34_Vz_71_Tesak', user_name='Vz. 71 Tesák', tier=10,
        vehicle_id=233, chassis_id=2036, turret_id=2036, gun_id=2036,
        gun_tag='_57_mm_automaticky_dvojkanon_535T', clip=(30, _AUTOCANNON_RPM), max_ammo=150,
        custom_shells=_shells('_57_mm_automaticky_dvojkanon_535T', 518, 57,
                              (32, 192, 178), (26, 247, 232), (50, 50, 50),
                              damage_devices=15),
        speed_fwd=65, speed_bwd=27, hull_hp=1360, turret_hp=340, armor_mm=30,
        reload_s=17., aim_s=2., disp=.40, vision_m=255, price=6100000,
        tree_row=11, tex_stem='Vz_71_Tesak', icon_pad=0.9, recoil_mask_depth=0.92,
        module_names={
            '_57_mm_automaticky_dvojkanon_535T': '57 mm automatický dvojkanón 535T',
            'UTD_20_71TD': 'UTD-20-71TD', 'Radiostanice_R_113': 'Radiostanice R-123T',
        },
        default_engine='UTD_20_71TD', default_engine_id=2036, default_engine_power=700,
        rotation_speed=56, turret_rotation_speed=60,
        description='Czechoslovak light tank with a 57 mm autocannon.',
        description_ru='Чехословацкий лёгкий танк с 57-мм автоматической пушкой.',
    ),
}

SQUALL = TrackedSpec(
    **_COMMON, **_AUTOCANNON, tag='Cz33_Vz_68_Squall', user_name='Vz. 68 Squall', tier=8,
    vehicle_id=234, chassis_id=2037, turret_id=2037, gun_id=2037,
    gun_tag='_50_mm_protiletadlovy_dvojkanon_ZK_500S', clip=(35, _AUTOCANNON_RPM), max_ammo=175,
    custom_shells=_shells('_50_mm_protiletadlovy_dvojkanon_ZK_500S', 521, 50,
                          (20, 182, 168), (16, 236, 215), (32, 50, 50),
                          damage_devices=12),
    speed_fwd=55, speed_bwd=21, hull_hp=880, turret_hp=220, armor_mm=30,
    reload_s=17., aim_s=2.2, disp=.40, vision_m=240, price=6200,
    tree_row=None, tex_stem='Vz_68_Squall', icon_pad=0.86, recoil_mask_depth=0.47, premium=True,
    module_names={
        '_50_mm_protiletadlovy_dvojkanon_ZK_500S': '50 mm protiletadlový dvojkanón ZK 500S',
        'UTD_20_68SD': 'UTD-20-68SD', 'Radiostanice_R_113': 'Radiostanice R-123S',
    },
    default_engine='UTD_20_68SD', default_engine_id=2037, default_engine_power=570,
    rotation_speed=47, turret_rotation_speed=42,
    description='Premium Czechoslovak light tank with a 50 mm autocannon.',
    description_ru='Премиумный чехословацкий лёгкий танк с 50-мм автоматической пушкой.',
)


def _install_broken_tracks(client_dir: Path, tags) -> None:
    models = client_dir/'Data/3d/Tanks/European'
    if not models.resolve().is_relative_to(client_dir.resolve()):
        return
    for tag in tags:
        scene = models/f'{tag}.sc2.dvpl'
        geometry = models/f'{tag}.scg.dvpl'
        if not all(path.is_file() and not path.is_symlink() for path in (scene, geometry)):
            continue
        sc2, scg = dvpl.read(scene), dvpl.read(geometry)
        updated_sc2, updated_scg = break_track_visuals(sc2, scg)
        # A retry can complete the CRC update if the geometry was already written.
        if scg != updated_scg:
            atomic_write(geometry, dvpl.encode(updated_scg))
        if sc2 != updated_sc2:
            atomic_write(scene, dvpl.encode(updated_sc2))


def install_czech_lt_branch(
    packages_dir: Path, client_dir: Path, *,
    tanks: list[str] | None = None, render_icons: bool = True,
) -> list[dict]:
    specs = {**CZECH_LT_BRANCH_SPECS, SQUALL.tag: SQUALL}
    selected = [specs[tag] for tag in tanks] if tanks is not None else list(CZECH_LT_BRANCH_SPECS.values())
    installed = [install_tracked_vehicle(packages_dir, client_dir, spec, render_icons=render_icons)
                 for spec in selected]
    if any(spec.gun_tag in HEAT_PER_ROUND for spec in selected):
        install_autocannon_wwise_audio(client_dir, packages_dir)
    tags = [spec.tag for spec in selected]
    _install_broken_tracks(client_dir, tags)
    install_czech_track_audio(client_dir, tags)
    return installed


def refresh_czech_assets(client_dir: Path) -> None:
    tags = (*CZECH_LT_BRANCH_SPECS, SQUALL.tag)
    _install_broken_tracks(client_dir, tags)
    install_czech_track_audio(client_dir, tags)
