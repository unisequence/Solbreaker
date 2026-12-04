Texture2D gSrc : register(t0);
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
    float2 _pad;
};

float4 PSMain(float4 pos : SV_Position, float2 uv : TEXCOORD0) : SV_Target {
    /* 9-tap Dual-Kawase / tent filter at configurable pixel radius */
    float2 d = inv_res * (blur_radius * 2.0);
    float3 sum = gSrc.Sample(gLinear, uv).rgb * 0.25;
    sum += gSrc.Sample(gLinear, uv + float2(-d.x, -d.y)).rgb * 0.125;
    sum += gSrc.Sample(gLinear, uv + float2( d.x, -d.y)).rgb * 0.125;
    sum += gSrc.Sample(gLinear, uv + float2(-d.x,  d.y)).rgb * 0.125;
    sum += gSrc.Sample(gLinear, uv + float2( d.x,  d.y)).rgb * 0.125;
    sum += gSrc.Sample(gLinear, uv + float2(-d.x * 1.5, 0.0)).rgb * 0.0625;
    sum += gSrc.Sample(gLinear, uv + float2( d.x * 1.5, 0.0)).rgb * 0.0625;
    sum += gSrc.Sample(gLinear, uv + float2(0.0, -d.y * 1.5)).rgb * 0.0625;
    sum += gSrc.Sample(gLinear, uv + float2(0.0,  d.y * 1.5)).rgb * 0.0625;
    return float4(sum, 1.0);
}
