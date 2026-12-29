# Bake the shaders into the executable so the game can launch offline.
function(mvp05_graphics_target target)
    set(mvp_smaa "${CMAKE_CURRENT_SOURCE_DIR}/vendor/smaa")
    set(mvp_fsr "${CMAKE_CURRENT_SOURCE_DIR}/vendor/fsr1")
    set(gpu "${XBE_SDK_DIR}/runtime/mvp05")
    set(work "${CMAKE_CURRENT_BINARY_DIR}/mvp05-shaders")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${gpu}/aa_composite.hlsl"
        "${mvp_smaa}/SMAA.hlsl" "${mvp_fsr}/ffx_fsr1.h" "${gpu}/fidelityfx.hlsl")
    file(READ "${gpu}/aa_composite.hlsl" MVP_AA_COMPOSITE)
    file(READ "${mvp_smaa}/SMAA.hlsl" SMAA_SOURCE)
    # We reuse the edge map without stencil. The three float2 edge detectors
    # must write zero for a flat pixel so a separate clear is unnecessary.
    string(REPLACE "discard;" "return float2(0, 0);" SMAA_SOURCE "${SMAA_SOURCE}")
    # Use the sampler slots already supplied by D3D12Backend::Pass.
    string(REGEX REPLACE "SamplerState LinearSampler [^\n]*" "SamplerState LinearSampler : register(s0);" SMAA_SOURCE "${SMAA_SOURCE}")
    string(REGEX REPLACE "SamplerState PointSampler [^\n]*" "SamplerState PointSampler : register(s1);" SMAA_SOURCE "${SMAA_SOURCE}")
    configure_file("${gpu}/antialias.h.in" "${work}/antialias.h" @ONLY)
    file(READ "${gpu}/fidelityfx.hlsl" FFX_COMMON)
    file(READ "${mvp_fsr}/ffx_fsr1.h" FSR_SOURCE)
    # Keep the HLSL string below the compiler's literal length limit.
    string(REGEX REPLACE "//[^\n]*" "" FSR_SOURCE "${FSR_SOURCE}")
    configure_file("${gpu}/fsr1.h.in" "${work}/fsr1.h" @ONLY)
    target_include_directories(${target} PRIVATE "${work}" "${mvp_smaa}")
endfunction()
