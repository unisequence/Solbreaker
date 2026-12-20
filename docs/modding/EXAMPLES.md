# Minimal Working Templates & Donor Checklist (`11.22`)

Every snippet below is verified against Blitz `11.22.0.1379_7407169` and `solbreaker/vehicle_data.py`, `solbreaker/catalog.py`, and `solbreaker/packs.py`.

## 1. Start From a Stock Donor Tank (Recommended)

Do not author a 400-line Blitz XML or `SC2` material graph from scratch unless you have to. Pick the closest stock tank in the client (same class, tier, turret/turretless layout, wheel/track count) and replace only what changes:

1. **Unpack donor files** with `solbreaker.dvpl.read()`:
   - `Data/XML/item_defs/vehicles/<nation>/<Donor>.xml.dvpl`
   - `Data/3d/Tanks/Parameters/<nation>/<Donor>.yaml.dvpl`
   - `Data/3d/Tanks/<NationDir>/<Donor>.{sc2,scg}.dvpl` (or select automatically via `solbreaker.wot_pc.sc2_patcher.select_donor_sc2()`)
2. **Rename/replace in `<Tag>.xml.dvpl`**:
   - Chassis tag under `<chassis>` (e.g. `Chassis_USSR_MyTank`), turret tag under `<turrets0>`, gun tag under `<guns>`, engine tag under `<engines>`.
   - `<userString>` and `<description>` keys to match your `manifest.json` `strings` entries.
   - `<hull><turretPositions><turret>` (in BigWorld **X right, Y up, Z forward** meters!) and `<turret><gunPosition>`.
   - `<armor>` values (`armor_1`..`armor_N`) matching your collision mesh material names.
   - `<shots>` under the gun referencing your custom shell tags.
3. **Rename/replace in `Parameters/<nation>/<Tag>.yaml.dvpl`**:
   - `resourcesPath.smallIconPath`: `"~res:/Gfx/UI/BattleScreenHUD/SmallTankIcons/<iconNation>-<Tag>"`
   - `resourcesPath.bigIconPath`: `"~res:/Gfx/UI/BigTankIcons/<iconNation>-<Tag>"`
   - `resourcesPath.blitzModelPath`: `"Tanks/<NationDir>/<Tag>.sc2"`
   - `resourcesPath.collisionMesh`: `"CollisionMeshes/<nation>-<Tag>.sc2"`
   - Optional `engineSoundPC`/`engineSoundNPC` or `hydropneumaticPitch`.
4. **Patch visual `SC2`/`SCG`** via `solbreaker.wot_pc.sc2_patcher._build_tank_sc2_from_template()` and build `CollisionMeshes` via `_build_sc2_scg(..., collision_mode=True)`.
5. **Register IDs in `manifest.json` `xml_patches`** using safe non-colliding IDs (`4000+` modules, `5000+` shells).

---

## 2. Minimal Valid `<Tag>.xml.dvpl` (Blitz `11.22`)

Verified against `solbreaker/vehicle_data.py` (`load_vehicle`, `load_ammunition`) and `solbreaker/wot_pc/blitz_xml.py`:

```xml
<root>
  <crew>
    <commander>radioman</commander>
    <gunner/>
    <driver/>
    <loader/>
  </crew>
  <speedLimits>
    <forward>60</forward>
    <backward>15</backward>
  </speedLimits>
  <invisibility>
    <moving>0.18</moving>
    <still>0.24</still>
    <firePenalty>0.36</firePenalty>
  </invisibility>
  <repairCost>0</repairCost>
  <crewXpFactor>1.0</crewXpFactor>
  <consumableSlots>3</consumableSlots>
  <provisionSlots>3</provisionSlots>
  <optDevicePreset>defaultPreset</optDevicePreset>
  <emblems>
    <default>ussr_star</default>
  </emblems>
  <camouflage>
    <tiling>1 1 0 0</tiling>
  </camouflage>

  <hull>
    <models>
      <undamaged>placeholder</undamaged>
      <destroyed>placeholder</destroyed>
      <exploded>placeholder</exploded>
    </models>
    <turretPositions>
      <!-- BigWorld coords: X right, Y up, Z forward (meters) -->
      <turret>0.0 1.45 0.15</turret>
    </turretPositions>
    <armor>
      <armor_1>120</armor_1>
      <armor_2>80</armor_2>
      <armor_3>45</armor_3>
    </armor>
    <primaryArmor>armor_1 armor_2 armor_3</primaryArmor>
    <weight>22000</weight>
    <maxHealth>1550</maxHealth>
    <ammoBayHealth>
      <maxHealth>210</maxHealth>
      <maxRegenHealth>140</maxRegenHealth>
      <repairCost>0</repairCost>
    </ammoBayHealth>
  </hull>

  <chassis>
    <Chassis_USSR_MyTank>
      <userString>#ussr_vehicles:Chassis_USSR_MyTank</userString>
      <description>#ussr_vehicles:Chassis_USSR_MyTank_descr</description>
      <tags/>
      <level>10</level>
      <price>0</price>
      <weight>10000</weight>
      <maxLoad>50000</maxLoad>
      <terrainResistance>1.0 1.1 1.9</terrainResistance>
      <brakeForce>45000</brakeForce>
      <rotationIsAroundCenter>true</rotationIsAroundCenter>
      <rotationSpeed>46</rotationSpeed>
      <shotDispersionFactors>
        <vehicleMovement>0.14</vehicleMovement>
        <vehicleRotation>0.14</vehicleRotation>
      </shotDispersionFactors>
      <bulkHealthFactor>3.0</bulkHealthFactor>
      <maxHealth>250</maxHealth>
      <maxRegenHealth>190</maxRegenHealth>
      <repairCost>0</repairCost>
      <armor>
        <leftTrack>20</leftTrack>
        <rightTrack>20</rightTrack>
      </armor>
      <hullPosition>0.0 0.0 0.0</hullPosition>
    </Chassis_USSR_MyTank>
  </chassis>

  <turrets0>
    <Turret_1_USSR_MyTank>
      <userString>#ussr_vehicles:Turret_1_USSR_MyTank</userString>
      <description>#ussr_vehicles:Turret_1_USSR_MyTank_descr</description>
      <tags/>
      <level>10</level>
      <price>0</price>
      <weight>11000</weight>
      <maxHealth>400</maxHealth>
      <rotationSpeed>38</rotationSpeed>
      <turretRotatorHealth>
        <maxHealth>170</maxHealth>
        <maxRegenHealth>85</maxRegenHealth>
        <repairCost>0</repairCost>
      </turretRotatorHealth>
      <circularVisionRadius>260</circularVisionRadius>
      <surveyingDeviceHealth>
        <maxHealth>120</maxHealth>
        <maxRegenHealth>60</maxRegenHealth>
        <repairCost>0</repairCost>
      </surveyingDeviceHealth>
      <gunPosition>0.0 0.35 1.10</gunPosition>
      <armor>
        <armor_1>240</armor_1>
        <armor_2>120</armor_2>
        <armor_3>65</armor_3>
      </armor>
      <primaryArmor>armor_1 armor_2 armor_3</primaryArmor>
      <guns>
        <_125mm_MyGun>shared
          <maxAmmo>40</maxAmmo>
          <pitchLimits>-15 6</pitchLimits>
          <reloadTime>8.2</reloadTime>
          <shotDispersionRadius>0.34</shotDispersionRadius>
          <aimingTime>2.1</aimingTime>
          <shotDispersionFactors>
            <turretRotation>0.10</turretRotation>
            <afterShot>3.5</afterShot>
            <whileGunDamaged>2.0</whileGunDamaged>
          </shotDispersionFactors>
          <invisibilityFactorAtShot>0.19</invisibilityFactorAtShot>
          <armor>
            <gun>40</gun>
          </armor>
          <shots>
            <_125mm_MyAPCR>
              <shell>shared<price>0</price></shell>
            </_125mm_MyAPCR>
            <_125mm_MyHE>
              <shell>shared<price>0</price></shell>
            </_125mm_MyHE>
          </shots>
        </_125mm_MyGun>
      </guns>
    </Turret_1_USSR_MyTank>
  </turrets0>

  <engines>
    <Engine_USSR_MyTank>shared</Engine_USSR_MyTank>
  </engines>

  <fuelTanks>
    <Large>shared</Large>
  </fuelTanks>

  <radios>
    <R123>shared</R123>
  </radios>
</root>
```

---

## 3. Minimal Valid `Data/3d/Tanks/Parameters/<nation>/<Tag>.yaml.dvpl`

Blitz stores visual/audio bindings and optional special-mechanic parameters here (suspension/speed/wheel physics live in `<Tag>.xml.dvpl`, not in `Parameters.yaml`):

```yaml
resourcesPath:
    smallIconPath: "~res:/Gfx/UI/BattleScreenHUD/SmallTankIcons/ussr-USSR_MyTank"
    bigIconPath: "~res:/Gfx/UI/BigTankIcons/ussr-USSR_MyTank"
    carouselBackgroundImagePath: ""
    statisticBackgroundImagePath: ""
    favoriteBackgroundImagePath: ""
    blitzModelPath: "Tanks/USSR/USSR_MyTank.sc2"
    collisionMesh: "CollisionMeshes/ussr-USSR_MyTank.sc2"
    smokeEffectPath: "FX/smoke_tank_type_black_new.sc2"
    fireEffectPathAlive: "FX/SmokeFire_tank_movement_new.sc2"
    fireEffectPathDead: "FX/Fire_and_Smoke.sc2"
    engineSoundPC: "tanks/pc/engine/ussr/mt"
    engineSoundNPC: "tanks/npc/engine/ussr/mt"
    chassisSoundPC: "tanks/pc/treads/mt"
    chassisSoundNPC: "tanks/npc/treads/mt"
textureTransform:
    hull:
        shear: [0.0, 0.0]
        scale: [1.0, 1.0]
        rotation: 0.0
        offset: [0.0, 0.0]
        enabled: true
    turret_01:
        shear: [0.0, 0.0]
        scale: [1.0, 1.0]
        rotation: 0.0
        offset: [0.0, 0.0]
        enabled: true
    gun_01:
        shear: [0.0, 0.0]
        scale: [1.0, 1.0]
        rotation: 0.0
        offset: [0.0, 0.0]
        enabled: true
```

Optional keys read by `solbreaker/vehicle_data.py`:
- `hydropneumaticPitch: [-11.0, 11.0]` — enables auto-hydropneumatic hull pitch (`[lo_deg, hi_deg]`, `lo_deg <= 0 <= hi_deg`).
- `mechanics: [{name: MovableArmor}]` — required alongside `<extras><armorsStatesController>` for movable armor.

---

## 4. Complete `xml_patches` Set in `manifest.json` (`11.22`)

Every standalone vehicle needs patches for `list.xml.dvpl`, all four component files (`chassis`, `turrets`, `engines`, `guns`), and `shells.xml.dvpl`. Note the safe ID ranges (`180..254` for vehicle `list.xml`, `4000+` for modules, `5000+` for shells) and all five `11.22` ballistic tags inside `shells.xml.dvpl`:

```json
"xml_patches": [
  {
    "target": "Data/XML/item_defs/vehicles/ussr/list.xml.dvpl",
    "op": "upsert_child",
    "parent": ".",
    "tag": "USSR_MyTank",
    "xml": "<USSR_MyTank><id>185</id><userString>#ussr_vehicles:USSR_MyTank</userString><shortUserString>#ussr_vehicles:USSR_MyTank_short</shortUserString><description>#ussr_vehicles:USSR_MyTank_descr</description><price>0<gold/></price><tags>mediumTank</tags><level>10</level></USSR_MyTank>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/chassis.xml.dvpl",
    "op": "upsert_child",
    "parent": "ids",
    "tag": "Chassis_USSR_MyTank",
    "xml": "<Chassis_USSR_MyTank>4501</Chassis_USSR_MyTank>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/turrets.xml.dvpl",
    "op": "upsert_child",
    "parent": "ids",
    "tag": "Turret_1_USSR_MyTank",
    "xml": "<Turret_1_USSR_MyTank>4501</Turret_1_USSR_MyTank>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/engines.xml.dvpl",
    "op": "upsert_child",
    "parent": "ids",
    "tag": "Engine_USSR_MyTank",
    "xml": "<Engine_USSR_MyTank>4501</Engine_USSR_MyTank>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/engines.xml.dvpl",
    "op": "upsert_child",
    "parent": "shared",
    "tag": "Engine_USSR_MyTank",
    "xml": "<Engine_USSR_MyTank><userString>#ussr_vehicles:Engine_USSR_MyTank</userString><description>#ussr_vehicles:Engine_USSR_MyTank_descr</description><tags>diesel</tags><level>10</level><price>0</price><notInShop>true</notInShop><weight>1000</weight><power>780</power><fireStartingChance>0.12</fireStartingChance><maxHealth>260</maxHealth><maxRegenHealth>130</maxRegenHealth><repairCost>0</repairCost></Engine_USSR_MyTank>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/guns.xml.dvpl",
    "op": "upsert_child",
    "parent": "ids",
    "tag": "_125mm_MyGun",
    "xml": "<_125mm_MyGun>4501</_125mm_MyGun>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/guns.xml.dvpl",
    "op": "upsert_child",
    "parent": "shared",
    "tag": "_125mm_MyGun",
    "xml": "<_125mm_MyGun><userString>#ussr_vehicles:_125mm_MyGun</userString><description>#ussr_vehicles:_125mm_MyGun_descr</description><tags/><level>10</level><price>0</price><notInShop>true</notInShop><impulse>0.44</impulse><recoil><lodDist>MEDIUM</lodDist><amplitude>0.56</amplitude><backoffTime>0.1</backoffTime><returnTime>0.4</returnTime></recoil><weight>2600</weight><maxHealth>220</maxHealth><maxRegenHealth>110</maxRegenHealth><repairCost>0</repairCost><effects>shot_main_mb</effects><shots><_125mm_MyAPCR><defaultPortion>0.75</defaultPortion><speed>1480</speed><gravity>9.81</gravity><maxDistance>720</maxDistance><piercingPower>265 250</piercingPower></_125mm_MyAPCR><_125mm_MyHE><defaultPortion>0.25</defaultPortion><speed>850</speed><gravity>9.81</gravity><maxDistance>720</maxDistance><piercingPower>65 65</piercingPower></_125mm_MyHE></shots></_125mm_MyGun>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/shells.xml.dvpl",
    "op": "upsert_child",
    "parent": ".",
    "tag": "_125mm_MyAPCR",
    "xml": "<_125mm_MyAPCR><blitz><blitzIconFrame>2</blitzIconFrame></blitz><id>5501</id><userString>#ussr_vehicles:_125mm_MyAPCR</userString><icon>ap_cr</icon><price>0</price><kind>ARMOR_PIERCING_CR</kind><caliber>125</caliber><isTracer>true</isTracer><effects>mediumAPCR</effects><damage><armor>420</armor><devices>165</devices></damage><normalizationAngle>2</normalizationAngle><ricochetAngle>70</ricochetAngle><defaultPortion>0.75</defaultPortion><speed>1480</speed><gravity>9.81</gravity><maxDistance>720</maxDistance><piercingPower>265 250</piercingPower></_125mm_MyAPCR>"
  },
  {
    "target": "Data/XML/item_defs/vehicles/ussr/components/shells.xml.dvpl",
    "op": "upsert_child",
    "parent": ".",
    "tag": "_125mm_MyHE",
    "xml": "<_125mm_MyHE><blitz><blitzIconFrame>0</blitzIconFrame></blitz><id>5502</id><userString>#ussr_vehicles:_125mm_MyHE</userString><icon>he</icon><price>0</price><kind>HIGH_EXPLOSIVE</kind><caliber>125</caliber><explosionRadius>2.7</explosionRadius><isTracer>true</isTracer><effects>mediumHighExplosive</effects><damage><armor>540</armor><devices>165</devices></damage><defaultPortion>0.25</defaultPortion><speed>850</speed><gravity>9.81</gravity><maxDistance>720</maxDistance><piercingPower>65 65</piercingPower></_125mm_MyHE>"
  }
]
```
