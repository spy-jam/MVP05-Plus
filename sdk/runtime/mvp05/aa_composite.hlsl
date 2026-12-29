// At the fielding camera distance a ball can be just four source pixels
// wide. Only soften the loss of a bright core surrounded by turf or dirt.
// On both surfaces R and G tend to exceed B. Test all four sides to reject
// long chalk lines, white uniforms, sky and signs. No position or history.
float GroundContrast(int2 p, float white) {
    int2 tap = clamp(p, int2(0, 0), int2(metrics.zw) - 1);
    float3 ground = input0.Load(int3(tap, 0)).rgb;
    float warm = min(ground.r, ground.g) - ground.b;
    float contrast = white - min(ground.r, min(ground.g, ground.b));
    return smoothstep(0.025, 0.08, warm) * smoothstep(0.18, 0.36, contrast);
}

float3 ProtectHighlight(int2 p, float3 source, float3 filtered) {
    float white = min(source.r, min(source.g, source.b));
    float loss = dot(source - filtered, float3(0.299, 0.587, 0.114));
    float amount = smoothstep(0.76, 0.9, white) * smoothstep(0.03, 0.13, loss);
    [branch] if (amount > 0) {
        int radius = max(2, int(round(metrics.w * (4.0 / 720.0))));
        int2 x = int2(radius, 0), y = int2(0, radius);
        float across = min(GroundContrast(p - x, white), GroundContrast(p + x, white));
        float along = min(GroundContrast(p - y, white), GroundContrast(p + y, white));
        // Retain at least half of the AA blend, even on a perfect match.
        filtered = lerp(filtered, source, 0.5 * amount * min(across, along));
    }
    return filtered;
}

// input0 is the field before MVP draws its overlays. input2 is the
// completed game image from that same frame. Compare exact source texels,
// so coordinates and letter shapes stay independent of output resolution.
float4 CompositeMvp(float4 pos, float4 smoothed) {
    int3 texel = int3(pos.xy, 0);
    float3 field = input0.Load(texel).rgb;
    float3 game = input2.Load(texel).rgb;
    float3 delta = abs(game - field);
    float changed = max(delta.r, max(delta.g, delta.b));
    // Ease into the original color at faint, partially transparent edges.
    float hud = smoothstep(1.0 / 255, 6.0 / 255, changed);
    float3 color = ProtectHighlight(texel.xy, field, smoothed.rgb);
    return float4(lerp(color, game, hud), 1);
}
