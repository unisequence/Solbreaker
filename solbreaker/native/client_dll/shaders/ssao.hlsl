Texture2D<float> gDepth : register(t0);
SamplerState gLinear : register(s0);
SamplerState gPoint  : register(s1);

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

float LinearizeDepth(float raw_d) {
    float d = (depth_reversed > 0.5) ? (1.0 - raw_d) : raw_d;
    float n = 0.5;
    float f = 2000.0;
    return (n * f) / max(f - d * (f - n), 1e-4);
}

float4 PSMain(float4 pos : SV_Position, float2 uv : TEXCOORD0) : SV_Target {
    if (has_depth < 0.5) return float4(1.0, 1.0, 1.0, 1.0);

    float raw0 = gDepth.SampleLevel(gPoint, uv, 0);
    float norm0 = (depth_reversed > 0.5) ? (1.0 - raw0) : raw0;
    if (norm0 >= 0.9995 || norm0 <= 0.0005) {
        return float4(1.0, 1.0, 1.0, 1.0);
    }

    float z0 = LinearizeDepth(raw0);
    /* Fade SSAO gracefully at long distance so distant hills/foliage stay clean */
    float dist_fade = saturate(1.0 - (z0 - 120.0) / 260.0);
    if (dist_fade <= 0.01) return float4(1.0, 1.0, 1.0, 1.0);

    float ang = frac(sin(dot(floor(pos.xy), float2(12.9898, 78.233))) * 43758.5453) * 6.2831853;
    float radius_px = clamp(28.0 / max(z0 * 0.12, 1.0), 3.5, 22.0);
    float2 step_uv = inv_res * radius_px;

    float occ = 0.0;
    const int SAMPLES = 16;
    [unroll]
    for (int i = 0; i < SAMPLES; i++) {
        float t = (i + 0.5) / (float)SAMPLES;
        float a = ang + i * 2.3999632;
        float2 dir = float2(cos(a), sin(a)) * (t * 0.85 + 0.15);
        float ds = gDepth.SampleLevel(gPoint, uv + dir * step_uv, 0);
        float zs = LinearizeDepth(ds);
        float diff = z0 - zs;
        float range = smoothstep(2.8, 0.18, abs(diff));
        float bias = 0.06 + z0 * 0.0035;
        occ += smoothstep(bias, bias + 0.35, diff) * range;
    }
    occ /= (float)SAMPLES;
    float ao = saturate(1.0 - occ * ssao_strength * dist_fade * 1.65);
    return float4(ao, ao, ao, 1.0);
}
