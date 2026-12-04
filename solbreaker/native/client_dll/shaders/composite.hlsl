Texture2D gScene : register(t0);
Texture2D gBloom : register(t1);
Texture2D gSSAO  : register(t2);
SamplerState gLinear : register(s0);

cbuffer PostParams : register(b0) {
    float2 inv_res;
    float  bloom_thresh;
    float  bloom_knee;
    float  bloom_intensity;
    float  ssao_strength;
    float  exposure;
    float  contrast;
    float  saturation;
    float  night_tint;
    float  has_depth;
    float  blur_radius;
    float  preset_id;
    float  time_sec;
    float  depth_reversed;
    float  is_hdr_target;
    float4 cutscene_fx; /* x=letterbox, y=jojo_rush, z=impact_flash, w=cutscene_only */
};

float3 ApplyCutsceneFX(float3 col, float2 uv) {
    float lb = cutscene_fx.x;
    float rush = cutscene_fx.y;
    float flash = cutscene_fx.z;
    if (rush > 0.01) {
        float2 d = uv - 0.5;
        float dist = length(d * float2(1.4, 1.0));
        float ang = atan2(d.y, d.x);
        float lines = pow(abs(sin(ang * 34.0 + time_sec * 24.0) * sin(ang * 19.0 - time_sec * 17.0)), 3.0);
        float edge = smoothstep(0.28, 0.78, dist);
        float3 jojo_grade = col * float3(1.12, 0.92, 1.18);
        col = lerp(col, jojo_grade, rush * 0.55);
        col += float3(1.0, 0.82, 0.28) * lines * edge * rush * 0.75;
        col *= 1.0 - edge * rush * 0.28;
    }
    if (flash > 0.01) {
        float3 inv = 1.0 - col * 0.7;
        col = lerp(col, inv + float3(0.25, 0.15, 0.35), flash * 0.72);
    }
    if (lb > 0.001) {
        float bar = lb * 0.115;
        float mask = smoothstep(bar - 0.004, bar + 0.004, uv.y) *
                     smoothstep(bar - 0.004, bar + 0.004, 1.0 - uv.y);
        col *= mask;
    }
    return saturate(col);
}

float3 ACESFilm(float3 x) {
    float a = 2.51;
    float b = 0.03;
    float c = 2.43;
    float d = 0.59;
    float e = 0.14;
    return saturate((x * (a * x + b)) / (x * (c * x + d) + e));
}

float4 PSMain(float4 pos : SV_Position, float2 uv : TEXCOORD0) : SV_Target {
    float4 src = gScene.Sample(gLinear, uv);
    if (cutscene_fx.w > 0.5) {
        return float4(ApplyCutsceneFX(src.rgb, uv), src.a);
    }
    float3 lin = (is_hdr_target > 0.5) ? max(src.rgb, 0.0) : pow(max(src.rgb, 0.0), 2.2);

    /* Apply soft 4-tap smoothed SSAO while protecting bright emissives */
    if (has_depth > 0.5 && ssao_strength > 0.01) {
        float2 o = inv_res * 1.5;
        float ao = 0.25 * (
            gSSAO.Sample(gLinear, uv + float2(-o.x, -o.y)).r +
            gSSAO.Sample(gLinear, uv + float2( o.x, -o.y)).r +
            gSSAO.Sample(gLinear, uv + float2(-o.x,  o.y)).r +
            gSSAO.Sample(gLinear, uv + float2( o.x,  o.y)).r
        );
        float lum_em = dot(lin, float3(0.2126, 0.7152, 0.0722));
        float ao_weight = saturate(1.0 - lum_em * 1.05);
        lin *= lerp(1.0, ao, ao_weight);
    }

    /* Night Cyber grading: cool deep shadows while preserving emissive punch */
    if (night_tint > 0.01) {
        float lum_n = dot(lin, float3(0.2126, 0.7152, 0.0722));
        float3 night_col = lin * float3(0.56, 0.72, 1.10);
        lin = lerp(lin, night_col, night_tint * saturate(1.1 - lum_n * 1.2));
    }

    /* Additive HDR Dual-Kawase Bloom */
    float3 bloom = gBloom.Sample(gLinear, uv).rgb;
    lin = lin * exposure + bloom * bloom_intensity;

    /* If we injected into a linear HDR target before DAVA's own tonemapper, keep linear HDR */
    if (is_hdr_target > 0.5) {
        float luma_h = dot(lin, float3(0.2126, 0.7152, 0.0722));
        lin = max(lerp(float3(luma_h, luma_h, luma_h), lin, saturation), 0.0);
        if (cutscene_fx.x > 0.001 || cutscene_fx.y > 0.01 || cutscene_fx.z > 0.01) {
            lin = ApplyCutsceneFX(saturate(lin), uv);
        }
        return float4(lin, src.a);
    }

    /* LDR backbuffer / sRGB target: ACES Filmic tonemap + contrast/vibrance + subtle vignette */
    float3 mapped = ACESFilm(lin * 1.08);
    float3 srgb = pow(max(mapped, 0.0), 1.0 / 2.2);
    srgb = saturate((srgb - 0.5) * contrast + 0.5);
    float luma = dot(srgb, float3(0.299, 0.587, 0.114));
    srgb = saturate(lerp(float3(luma, luma, luma), srgb, saturation));

    float2 v = (uv - 0.5) * 1.35;
    float vig = 1.0 - dot(v, v) * (0.14 + night_tint * 0.12);
    srgb *= saturate(vig);
    if (cutscene_fx.x > 0.001 || cutscene_fx.y > 0.01 || cutscene_fx.z > 0.01) {
        srgb = ApplyCutsceneFX(srgb, uv);
    }

    return float4(srgb, src.a);
}
