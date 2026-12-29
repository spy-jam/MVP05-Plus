#define FFX_GPU 1
#define FFX_HALF 0
#define FFX_STATIC
#define FFX_PARAMETER_IN in
#define FFX_PARAMETER_OUT out
#define FFX_PARAMETER_INOUT inout
#define FFX_TRUE true
#define FFX_FALSE false
#define FfxBoolean bool
#define FfxFloat32 float
#define FfxFloat32x2 float2
#define FfxFloat32x3 float3
#define FfxFloat32x4 float4
#define FfxUInt32 uint
#define FfxUInt32x2 uint2
#define FfxUInt32x4 uint4
#define FfxInt32x2 int2
#define ffxBroadcast2(x) ((float2)(x))
#define ffxBroadcast3(x) ((float3)(x))
#define ffxBroadcast4(x) ((float4)(x))
#define ffxAsFloat asfloat
#define ffxAsUInt32 asuint
#define ffxReciprocal rcp
#define ffxApproximateReciprocalMedium rcp
#define ffxApproximateReciprocalSquareRoot rsqrt
#define ffxApproximateReciprocal(x) rcp(max((x), 1e-20))
#define ffxFract frac
#define ffxSaturate saturate
#define ffxSqrt sqrt
#define ffxMin min
#define ffxMin3(a,b,c) min(min(a,b),c)
#define ffxMax3(a,b,c) max(max(a,b),c)
#define ffxIsGreaterThanZero(x) ((x)>0)
uint ffxPackHalf2x16(float2 x) { return f32tof16(x.x) | (f32tof16(x.y) << 16); }
