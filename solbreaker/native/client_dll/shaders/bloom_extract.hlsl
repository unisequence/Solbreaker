Texture2D gScene : register(t0);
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
};

float3 ToLinear(float3 c) {
    return (is_hdr_target > 0.5) ? max(c, 0.0) : pow(max(c, 0.0), 2.2);
}

float4 PSMain(float4 pos : SV_Position, float2 uv : TEXCOORD0) : SV_Target {
    float2 o = inv_res * 0.75;
    float3 c = 0.25 * (
        ToLinear(gScene.Sample(gLinear, uv + float2(-o.x, -o.y)).rgb) +
        ToLinear(gScene.Sample(gLinear, uv + float2( o.x, -o.y)).rgb) +
        ToLinear(gScene.Sample(gLinear, uv + float2(-o.x,  o.y)).rgb) +
        ToLinear(gScene.Sample(gLinear, uv + float2( o.x,  o.y)).rgb)
    );

    float lum = max(max(c.r, c.g), c.b);
    float knee = max(bloom_knee, 1e-4);
    float soft = clamp(lum - bloom_thresh + knee, 0.0, 2.0 * knee);
    soft = (soft * soft) / (4.0 * knee);
    float contrib = max(soft, lum - bloom_thresh) / max(lum, 1e-4);
    float chroma = max(max(c.r, c.g), c.b) - min(min(c.r, c.g), c.b);
    float neon_boost = 1.0 + chroma * (0.65 + night_tint * 0.9);
    return float4(c * contrib * neon_boost, 1.0);
}
