// Zero-dependency WebGL 2 renderer. Column vectors, metres, Y up, nose along -Z.
const rad = Math.PI / 180;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const plus = (a, b) => a.map((v, i) => v + b[i]);
const times = (a, x) => a.map(v => v * x);
const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const zero = [0, 0, 0];
const identity = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];

function multiply(a, b) {
    return b.map((_, i) => {
        const j = i & 12, k = i & 3;
        return a[k]*b[j] + a[k+4]*b[j+1] + a[k+8]*b[j+2] + a[k+12]*b[j+3];
    });
}

function child(parent, p, anchor = zero) {
    const y = rad*p.yaw, x = rad*p.pitch, z = rad*p.roll;
    const cy = Math.cos(y), sy = Math.sin(y), cx = Math.cos(x), sx = Math.sin(x);
    const cz = Math.cos(z), sz = Math.sin(z);
    const yaw = [cy,0,-sy,0, 0,1,0,0, sy,0,cy,0, 0,0,0,1];
    const pitch = [1,0,0,0, 0,cx,sx,0, 0,-sx,cx,0, 0,0,0,1];
    const roll = [cz,sz,0,0, -sz,cz,0,0, 0,0,1,0, 0,0,0,1];
    const m = multiply(multiply(yaw, pitch), roll);
    const sc = p.scale ?? 1;
    const kx = (p.sx ?? 1) * sc, ky = (p.sy ?? 1) * sc, kz = (p.sz ?? 1) * sc;
    for (let i=0; i<4; ++i) { m[i] *= kx; m[i+4] *= ky; m[i+8] *= kz; }
    m.splice(12, 3, ...plus(anchor, [p.dx, p.dy, p.dz]));
    return multiply(parent, m);
}

// The same pivot chain as geometry.assemble. A casemate still owns a gun joint.
export function framesWithParents(recipe, meshes) {
    const hull = meshes[1].hardpoints;
    const mount = recipe.turret.none || !meshes[2].hasTurret ? hull : meshes[2].hardpoints;
    const c = child(identity, recipe.chassis);
    const lift = Math.max(-hull.clearance, meshes[0].hardpoints.trackTop - hull.trackTop);
    const h = child(c, recipe.hull, plus(hull.hull,[0,lift,0]));
    const t = child(h, recipe.turret, hull.turret);
    const g = child(t, recipe.gun, mount.gun);
    const parents = {chassis: c, hull: h, turret: t, gun: g};
    return {
        frames: [c, h, t, g, ...recipe.extras.map(e => child(parents[e.parent], e))],
        parents: [identity, c, h, t, ...recipe.extras.map(e => parents[e.parent])],
    };
}
export function frames(recipe, meshes) {
    return framesWithParents(recipe, meshes).frames;
}

function axes(yaw, elevation) {
    const a = yaw*rad, b = elevation*rad;
    const right = [Math.cos(a), 0, -Math.sin(a)];
    const back = [Math.sin(a)*Math.cos(b), Math.sin(b), Math.cos(a)*Math.cos(b)];
    return [right, cross(back, right), back];
}

function camera([r, u, b], center, height, aspect, ortho, dist = height * (ortho ? 4 : 1.94)) {
    const eye = plus(center, times(b, dist));
    const view = [r[0],u[0],b[0],0, r[1],u[1],b[1],0, r[2],u[2],b[2],0,
                  -dot(eye,r),-dot(eye,u),-dot(eye,b),1];
    const n = Math.min(.075, .03*dist), f = dist + Math.max(100, 8*height);
    const h = 2*(ortho ? 1 : dist) / height;
    const projection = [h/aspect,0,0,0, 0,h,0,0, 0,0,(ortho ? -2 : -f-n)/(f-n),ortho ? 0 : -1,
                        0,0,(ortho ? -f-n : -2*n*f)/(f-n),ortho ? 1 : 0];
    return {vp: multiply(projection, view), eye};
}

// Match the 11.22 carousel/tree view. The body determines scale, even with a long gun.
// Use an off-axis frustum: aiming the eye at the middle of the entire mesh changes
// both the apparent barrel angle and the amount of roof visible on each build.
function carouselCamera(vertices, gunStart, gunEnd, scale, aspect) {
    const basis = axes(-149.75,36.25);
    const [right,up,back] = basis;
    const center = [0,1.42*scale,0];
    let distance = 18*scale;
    let minX=Infinity, maxX=-Infinity, minY=Infinity, maxY=-Infinity;
    for (let i=0; i<vertices.length; i+=3) {
        const depth = vertices[i]*back[0] + (vertices[i+1]-center[1])*back[1] + vertices[i+2]*back[2];
        distance = Math.max(distance,1.4*depth);
    }
    for (let i=0; i<vertices.length; i+=3) {
        if (i>=gunStart && i<gunEnd) continue;
        const x = vertices[i], y = vertices[i+1]-center[1], z = vertices[i+2];
        const ratio = distance / (distance - x*back[0] - y*back[1] - z*back[2]);
        const u = (x*right[0] + z*right[2])*ratio;
        const v = (x*up[0] + y*up[1] + z*up[2])*ratio;
        minX = Math.min(minX,u);
        maxX = Math.max(maxX,u);
        minY = Math.min(minY,v);
        maxY = Math.max(maxY,v);
    }
    // Leave room to the left of the hull and allow aerials to extend above the frame.
    const height = Math.max(5.4*scale,-minY/.64,(maxY-minY)/1.12,(maxX-minX)/(.94*aspect));
    const width = height*aspect;
    const cx = clamp(.5625,.03-minX/width,.97-maxX/width);
    const cy = clamp(.375,maxY/height-.13,.99+minY/height);
    const view = camera(basis,center,height,aspect,false,distance);
    for (let j=0; j<16; j+=4) {
        view.vp[j] += (2*cx-1)*view.vp[j+3];
        view.vp[j+1] += (1-2*cy)*view.vp[j+3];
    }
    return view;
}

const VERTEX = '#version 300 es\n' + `
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 uv;
layout(location=3) in vec4 tangent;
uniform mat4 vp, model, lightVP;
out vec3 world, n, t, b, shadowCoord;
out vec2 st;
void main(){
    vec4 p = model * vec4(position,1.);
    world = p.xyz;
    st = uv;
    n = normalize(mat3(model) * normal);
    t = normalize(mat3(model) * tangent.xyz);
    b = cross(n,t) * tangent.w;
    shadowCoord = (lightVP*p).xyz * .5 + .5;
    gl_Position = vp * p;
}
`;
const SHADOW = '#version 300 es\n' + `
precision highp float;
in vec2 st;
uniform sampler2D paint;
void main() {
    if (texture(paint, st).a < .35) discard;
}
`;

const FRAGMENT = '#version 300 es\n' + `
precision highp float;
in vec3 world, n, t, b, shadowCoord;
in vec2 st;
uniform vec3 eye, lightDir, bounds, center;
uniform sampler2D paint, normals, surface;
uniform highp sampler2DShadow depthMap;
uniform int floorMode;
uniform float icon, portraitHeight, trackScroll;
uniform vec3 tint;
out vec4 color;
vec3 applyTint(vec3 c, vec3 t) {
    if (abs(t.x) < .001 && abs(t.y - 1.) < .001 && abs(t.z - 1.) < .001) return c;
    vec4 K = vec4(0., -1./3., 2./3., -1.);
    vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
    vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
    float d = q.x - min(q.w, q.y);
    float e = 1e-10;
    vec3 hsv = vec3(abs(q.z + (q.w - q.y) / (6. * d + e)), d / (q.x + e), q.x);
    hsv.x = fract(hsv.x + t.x / 360.);
    hsv.y = clamp(hsv.y * t.y, 0., 1.);
    hsv.z = clamp(hsv.z * t.z, 0., 1.);
    vec4 K2 = vec4(1., 2./3., 1./3., 3.);
    vec3 p2 = abs(fract(hsv.xxx + K2.xyz) * 6. - K2.www);
    return hsv.z * mix(K2.xxx, clamp(p2 - K2.xxx, 0., 1.), hsv.y);
}

float visibility(){
    vec3 sc = shadowCoord;
    if(min(sc.x,sc.y)<0. || max(sc.x,sc.y)>1.) return 1.;
    sc.z -= .00023;
    float sum = 0.;
    for(int x = -1; x<=1; ++x)
        for(int y = -1; y<=1; ++y)
            sum += texture(depthMap, sc + vec3(float(x),float(y),0.) * .00078);
    return sum / 9.;
}

float grid(vec2 p) {
    vec2 g = abs(fract(p - .5) - .5) / max(fwidth(p), vec2(.0001));
    return 1. - smoothstep(.1, .95, min(g.x, g.y));
}

void main(){
    if (floorMode == 1) {
        vec2 p = world.xz;
        vec2 q = (p-center.xz)/max(bounds.xz,vec2(.1));
        float vignette = 1.-smoothstep(.75,2.1, length(q));
        float ink = (grid(p)*.18 + grid(p*.2)*.11) * vignette;
        float contact = exp(-dot(q*q,q*q)*12.);
        float shade = max((1.-visibility())*.58, contact*.95);
        color = vec4(mix(vec3(.48,.63,.70),vec3(.018,.035,.059),smoothstep(0.,.20,shade)),
                     max(ink, shade));
        return;
    }
    vec2 uv = st + vec2(0., trackScroll);
    vec4 sampleColor = texture(paint, uv);
    if(sampleColor.a < .35) discard;
    vec3 base = pow(applyTint(sampleColor.rgb, tint), vec3(2.2));
    vec2 xy = texture(normals, uv).rg * 2. - 1.;
    vec3 mapped = vec3(xy, sqrt(max(1.-dot(xy,xy),.001)));
    vec3 N = normalize(mat3(normalize(t),normalize(b),normalize(n)) * mapped);
    vec3 V = normalize(eye-world);
    vec3 L = lightDir;
    vec3 H = normalize(L+V);
    vec2 rm = texture(surface, uv).rg;
    float rough = clamp(rm.r,.32,.96), metal = rm.g;
    float light = visibility();
    float diffuse = max(dot(N,L),0.) * light;
    float fresnel = pow(1.-clamp(dot(N,V),0.,1.),4.);
    float rim = max(dot(N,normalize(vec3(.72,.48,.58))),0.);
    float fill = max(dot(N,normalize(vec3(-.2,.36,.95))),0.);
    float ambient = mix(.22,.96,N.y*.5+.5);
    float power = mix(172.,8.,rough*rough);
    vec3 spec = mix(vec3(.046),base,metal) *
                pow(max(dot(N,H),0.),power) * ((power+2.)*.18) * light;
    vec3 lit = base * (vec3(.79,.88,1.)*ambient + vec3(1.,.945,.84)*diffuse*1.95
                        + vec3(.45,.61,.8)*fill + .23*max(dot(N,V),0.));
    lit += spec * (.26+.74*diffuse);
    lit += vec3(.70,.86,1.) * (rim*rim*.065 + fresnel*(.025 + rim*.34));
    float occlusion = smoothstep(0.,max(.3,bounds.y*1.35),world.y);
    lit *= mix(.70,1.06,occlusion)*mix(.97,1.18,icon);
    float alpha = 1.;
    if (portraitHeight > 0.) {
        // The small carousel frame needs a broad top light and a dark track silhouette.
        float edge = 1. - clamp(dot(N,V),0.,1.);
        lit = base * (.25*ambient + .08*fill + 1.64*diffuse) + min(.24*spec,vec3(.17));
        lit *= mix(.48,1.,occlusion) * (1.-.49*edge*edge);
        alpha = smoothstep(0.,.022*portraitHeight,gl_FragCoord.y);
    }
    color = vec4(pow(lit/(1.+.38*lit),vec3(1./2.2)),alpha);
}
`;

function program(gl, fragment) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX],[gl.FRAGMENT_SHADER, fragment]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, source);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
        gl.deleteShader(s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    const u = {p};
    for (const key of ['vp','model','eye','lightDir','lightVP','bounds','center','floorMode','icon','portraitHeight','trackScroll','tint']) {
        u[key] = gl.getUniformLocation(p,key);
    }
    ['paint','normals','surface','depthMap'].forEach((name,slot) => {
        gl.uniform1i(gl.getUniformLocation(p, name), slot);
    });
    return u;
}

const DOF_VERT = '#version 300 es\n' + `
out vec2 uv;
void main() {
    vec2 p = vec2((gl_VertexID == 1) ? 3. : -1., (gl_VertexID == 2) ? 3. : -1.);
    uv = p * .5 + .5;
    gl_Position = vec4(p, 0., 1.);
}
`;
const DOF_FRAG = '#version 300 es\n' + `
precision highp float;
in vec2 uv;
uniform sampler2D sceneColor, sceneDepth;
uniform vec2 texel;
uniform float nearP, farP, focusDist, focusRange, orthoFlag;
out vec4 color;
float linDepth(float d) {
    if (orthoFlag > .5) return mix(nearP, farP, d);
    float z = d * 2. - 1.;
    return (2. * nearP * farP) / max(farP + nearP - z * (farP - nearP), .0001);
}
void main() {
    vec4 centerCol = texture(sceneColor, uv);
    float d0 = texture(sceneDepth, uv).r;
    if (d0 >= .9999) { color = centerCol; return; }
    float z0 = linDepth(d0);
    float coc = smoothstep(focusRange, focusRange * 3.4, abs(z0 - focusDist));
    float radius = coc * 3.2;
    if (radius < .22) { color = centerCol; return; }
    const vec2 taps[12] = vec2[12](
        vec2(1.,0.), vec2(.5,.866), vec2(-.5,.866), vec2(-1.,0.), vec2(-.5,-.866), vec2(.5,-.866),
        vec2(.52,.22), vec2(-.22,.52), vec2(-.52,-.22), vec2(.22,-.52), vec2(.28,-.72), vec2(-.72,.28)
    );
    vec4 acc = centerCol * 2.;
    float wSum = 2.;
    for (int i = 0; i < 12; ++i) {
        vec2 off = taps[i] * radius * texel;
        float ds = texture(sceneDepth, uv + off).r;
        if (ds >= .9999) continue;
        vec4 cs = texture(sceneColor, uv + off);
        float w = i < 6 ? 1. : .75;
        acc += cs * w;
        wSum += w;
    }
    color = acc / wSum;
}
`;

function dofProgram(gl) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, DOF_VERT],[gl.FRAGMENT_SHADER, DOF_FRAG]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, source);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
        gl.deleteShader(s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    const u = {p};
    for (const key of ['texel','nearP','farP','focusDist','focusRange','orthoFlag']) u[key] = gl.getUniformLocation(p, key);
    gl.uniform1i(gl.getUniformLocation(p, 'sceneColor'), 0);
    gl.uniform1i(gl.getUniformLocation(p, 'sceneDepth'), 1);
    return u;
}

function sceneTarget(gl, w, h) {
    const colorTex = gl.createTexture(), depthTex = gl.createTexture(), buffer = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, colorTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindTexture(gl.TEXTURE_2D, depthTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.DEPTH_COMPONENT24, w, h, 0, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindFramebuffer(gl.FRAMEBUFFER, buffer);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, colorTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, depthTex, 0);
    const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.bindTexture(gl.TEXTURE_2D, null);
    if (!ok) {
        gl.deleteTexture(colorTex); gl.deleteTexture(depthTex); gl.deleteFramebuffer(buffer);
        return null;
    }
    return {w, h, colorTex, depthTex, buffer};
}

function unpack(text, Type) {
    const data = atob(text), bytes = new Uint8Array(data.length);
    for (let i=0; i<data.length; ++i) bytes[i] = data.charCodeAt(i);
    return new Type(bytes.buffer);
}

function bindBuffers(gl, data, indices) {
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vertex = gl.createBuffer(), index = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,vertex);
    gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,index);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
    for (const [slot,size,off] of [[0,3,0],[1,3,12],[2,2,24],[3,4,32]]) {
        gl.enableVertexAttribArray(slot);
        gl.vertexAttribPointer(slot,size,gl.FLOAT,false,48,off);
    }
    gl.bindVertexArray(null);
    return {vao, vertex, index, data, indices, count: indices.length};
}

function surfaceTexture(gl, image) {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    if (Array.isArray(image)) {
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([...image,255]));
    } else {
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
    }
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
    return tex;
}

function shadowTarget(gl) {
    const size = 1536, tex = gl.createTexture(), buffer = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D,tex);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.DEPTH_COMPONENT24,size,size,0,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT,null);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_MODE,gl.COMPARE_REF_TO_TEXTURE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_FUNC,gl.LEQUAL);
    gl.bindFramebuffer(gl.FRAMEBUFFER,buffer);
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.TEXTURE_2D,tex,0);
    gl.drawBuffers([gl.NONE]);
    gl.readBuffer(gl.NONE);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw Error('WebGL depth buffer');
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    gl.bindTexture(gl.TEXTURE_2D,null);
    return {size, tex, buffer};
}

export class Viewer {
    constructor(canvas) {
        this.canvas = canvas;
        const gl = this.gl = canvas.getContext('webgl2', {alpha:true, antialias:true, premultipliedAlpha:false});
        if (!gl) throw Error('WebGL 2');
        this.shader = program(gl, FRAGMENT);
        this.depthShader = program(gl, SHADOW);
        this.dofShader = dofProgram(gl);
        this.dofVao = gl.createVertexArray();
        this.sceneFbo = null;
        this.shadow = shadowTarget(gl);
        this.defaults = [[129,126,117],[128,128,255],[167,25,0]].map(c => surfaceTexture(gl,c));
        const floor = [[-1,-1],[1,-1],[1,1],[-1,1]].flatMap(([x,z]) =>
            [x*256,-.012,z*256, 0,1,0, 0,0, 1,0,0,1]);
        this.floor = bindBuffers(gl, new Float32Array(floor), new Uint32Array([0,1,2,0,2,3]));
        this.batches = [];
        this.maps = new Map();
        this.grid = true;
        this.ortho = false;
        this.zoom = 1;
        this.targetZoom = null;
        this.lastFrameAt = 0;
        this.pan = zero;
        this.yaw = -126;
        this.elevation = 19;
        this.camAnim = null;
        this.dropAnim = null;
        this.preview = {hullYaw: 0, turretYaw: 0, gunPitch: 0, trackScroll: 0, pitchRock: 0};
        this.controls();
        new ResizeObserver(() => this.draw()).observe(canvas);
    }

    controls() {
        const c = this.canvas;
        let drag = null;
        c.addEventListener('contextmenu', e => e.preventDefault());
        c.addEventListener('auxclick', e => { if (e.button === 1) e.preventDefault(); });
        c.addEventListener('pointerdown', e => {
            if (drag) return;
            if (this.onPointerDown?.(e)) return;
            if (e.button === 1) e.preventDefault();
            c.setPointerCapture(e.pointerId);
            const middle = e.button === 1;
            const zoom = (middle || (e.button === 0 && e.altKey)) && e.ctrlKey;
            const pan = !zoom && (e.button === 2 || (middle && e.shiftKey) || (e.button === 0 && e.shiftKey));
            drag = {id:e.pointerId, button:e.button, pan, zoom,
                    x:e.clientX, y:e.clientY, startX:e.clientX, startY:e.clientY, moved:false};
        });
        c.addEventListener('lostpointercapture', () => {drag = null;});
        c.addEventListener('pointerup', e => {
            if (drag?.id !== e.pointerId) return;
            const clicked = drag.button === 0 && !drag.moved && !e.shiftKey && !e.altKey && !e.ctrlKey;
            drag = null;
            if (clicked) this.onClick?.(e);
        });
        c.addEventListener('pointermove', e => {
            if (drag?.id !== e.pointerId) {
                this.onHover?.(e);
                return;
            }
            if (!this.batches.length) return;
            const x = e.clientX-drag.x, y = e.clientY-drag.y;
            if (!drag.moved && Math.hypot(e.clientX-drag.startX, e.clientY-drag.startY) > 4) drag.moved = true;
            drag.x = e.clientX;
            drag.y = e.clientY;
            if (drag.zoom) {
                this.camAnim = null;
                this.targetZoom = null;
                this.zoom = clamp(this.zoom * Math.exp(-y * .01), .33, 6);
            } else if (drag.pan) {
                this.camAnim = null;
                const [right, up] = axes(this.yaw,this.elevation);
                const step = this.height / (this.zoom * c.clientHeight);
                this.pan = plus(this.pan, plus(times(right,-x*step),times(up,y*step)));
            } else {
                this.camAnim = null;
                this.yaw = (this.yaw-x*.32)%360;
                this.elevation = clamp(this.elevation+y*.28,-89.99,89.99);
            }
            this.draw();
        });
        c.addEventListener('wheel', e => {
            e.preventDefault();
            this.camAnim = null;
            const base = this.targetZoom ?? this.zoom;
            const factor = Math.exp(-e.deltaY * (e.deltaMode ? .045 : .0014));
            const next = clamp(base * factor, .33, 6);
            if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
                this.zoom = next;
                this.targetZoom = null;
            } else {
                this.targetZoom = next;
            }
            this.draw();
        },{passive:false});
        c.addEventListener('dblclick', () => {
            if (this.onDblClick?.()) return;
            this.view('home');
        });
        c.addEventListener('keydown', e => {
            if (e.key === 'Home') this.view('home');
            else if (e.key === 'ArrowLeft') this.yaw += 8;
            else if (e.key === 'ArrowRight') this.yaw -= 8;
            else if (e.key === 'ArrowUp') this.elevation = Math.min(89.99,this.elevation+5);
            else if (e.key === 'ArrowDown') this.elevation = Math.max(-89.99,this.elevation-5);
            else return;
            e.preventDefault();
            this.draw();
        });
    }

    async load(recipe, meshes) {
        const gl = this.gl;
        const needed = new Set();
        const active = this.active = {meshes};
        const visible = meshes.map((item, index) =>
            index === 2 && (recipe.turret.none || !item.hasTurret) ? [] : item.submeshes);
        for (const chunk of visible.flat()) {
            for (const name of [chunk.texture,chunk.normalMap,chunk.roughMap]) if (name) needed.add(name);
        }
        let warnings = 0;
        await Promise.all([...needed].map(async name => {
            if (this.maps.has(name)) return;
            try {
                const response = await fetch('/api/texture?path=' + encodeURIComponent(name));
                if (!response.ok) throw Error(name);
                const image = await createImageBitmap(await response.blob(),
                    {colorSpaceConversion:'none',premultiplyAlpha:'none'});
                if (active === this.active) {
                    gl.activeTexture(gl.TEXTURE0);
                    this.maps.set(name,surfaceTexture(gl,image));
                }
                image.close();
            } catch {
                warnings++;
            }
        }));
        if (active !== this.active) return;
        for (const [key,tex] of this.maps) {
            if (!needed.has(key)) {
                gl.deleteTexture(tex);
                this.maps.delete(key);
            }
        }
        for (const batch of this.batches) {
            gl.deleteBuffer(batch.vertex);
            gl.deleteBuffer(batch.index);
            gl.deleteVertexArray(batch.vao);
        }
        this.batches = visible.flatMap((list, part) => list.map(chunk => {
            const batch = bindBuffers(gl, unpack(chunk.vertices,Float32Array), unpack(chunk.indices,Uint32Array));
            batch.part = part;
            batch.isTrack = part === 0 && /track/i.test((chunk.name || '') + ' ' + (chunk.texture || ''));
            batch.maps = [chunk.texture,chunk.normalMap,chunk.roughMap].map((k,i) => this.maps.get(k) || this.defaults[i]);
            return batch;
        }));
        this.meshes = meshes;
        // Batches are ordered by part. xyz contributes 3 of 12 floats per vertex.
        const endOf = index => this.batches.reduce((n,b) => n + (b.part<=index ? b.data.length/4 : 0),0);
        this.gunStart = endOf(2);
        this.gunEnd = endOf(3);
        this.vertices = new Float32Array(endOf(Infinity));
        this.recoil = null;
        this.muzzleFlash = null;
        this.resetPreview(false);
        this.place(recipe,true);
        return warnings;
    }

    triggerRecoil(caliber = 120, mass = 50) {
        if (!this.lastRecipe || !this.meshes) return;
        let minZ = 0, mx = 0, my = 0;
        for (const batch of this.batches) {
            if (batch.part !== 3) continue;
            const d = batch.data;
            for (let i = 0; i < d.length; i += 12) {
                if (d[i+2] < minZ) { minZ = d[i+2]; mx = d[i]; my = d[i+1]; }
            }
        }
        this.recoil = {
            start: performance.now(),
            kick: clamp(caliber / 300, 0.14, 0.55),
            rock: clamp((caliber / Math.max(15, mass)) * 0.75, 0.6, 4.5),
            tip: [mx, my, minZ - 0.12],
            radius: clamp(caliber / 4.2, 20, 62),
        };
        this.draw();
    }

    triggerAssemblyAnim(spin = false) {
        if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
        this.dropAnim = {start: performance.now(), duration: 420};
        if (spin) {
            const targetYaw = this.yaw;
            this.yaw = (this.yaw - 16) % 360;
            this.animateCamera({yaw: targetYaw}, 440);
        }
        this.draw();
    }

    resetPreview(redraw = true) {
        this.preview = {hullYaw: 0, turretYaw: 0, gunPitch: 0, trackScroll: 0, pitchRock: 0};
        if (redraw && this.lastRecipe) { this.applyPreview(); this.draw(); }
    }

    setPreview(patch) {
        Object.assign(this.preview, patch);
        this.applyPreview();
        this.draw();
    }

    applyPreview(kickZ = 0, extraRock = 0) {
        if (!this.lastRecipe || !this.meshes) return;
        const p = this.preview;
        const r = structuredClone(this.lastRecipe);
        r.chassis.yaw = (r.chassis.yaw || 0) + p.hullYaw;
        r.turret.yaw = (r.turret.yaw || 0) + p.turretYaw;
        r.gun.pitch = (r.gun.pitch || 0) + p.gunPitch;
        if (kickZ) r.gun.dz = (r.gun.dz || 0) + kickZ;
        const rock = (p.pitchRock || 0) + extraRock;
        if (rock) r.hull.pitch = (r.hull.pitch || 0) + rock;
        const chain = framesWithParents(r, this.meshes);
        this.partFrames = chain.frames;
        this.parentFrames = chain.parents;
        for (const batch of this.batches) batch.model = chain.frames[batch.part];
        if (!kickZ && !extraRock) this._recomputeBounds(false);
        this.light = null;
    }

    _recomputeBounds(updateFootprint = false) {
        const lo = [Infinity,Infinity,Infinity], hi = times(lo,-1);
        let cursor = 0;
        const undercarriage = updateFootprint ? this.batches.filter(b => b.part === 0) : null;
        for (const batch of this.batches) {
            const m = batch.model;
            const d = batch.data;
            for (let i=0; i<d.length; i+=12) {
                for (let j=0; j<3; ++j) {
                    const value = m[j]*d[i] + m[j+4]*d[i+1] + m[j+8]*d[i+2] + m[j+12];
                    this.vertices[cursor++] = value;
                    lo[j] = Math.min(lo[j],value);
                    hi[j] = Math.max(hi[j],value);
                }
            }
            if (undercarriage && batch === undercarriage.at(-1)) {
                this.footprint = plus(hi,times(lo,-1));
                this.contact = times(plus(hi,lo),.5);
            }
        }
        this.dimensions = plus(hi,times(lo,-1));
        this.center = times(plus(hi,lo),.5);
    }

    animateCamera(target, duration = 320) {
        if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches || !this.focus) {
            if (target.yaw !== undefined) this.yaw = target.yaw;
            if (target.elevation !== undefined) this.elevation = target.elevation;
            if (target.zoom !== undefined) this.zoom = target.zoom;
            if (target.height !== undefined) this.height = target.height;
            if (target.focus !== undefined) this.focus = target.focus;
            if (target.pan !== undefined) this.pan = target.pan;
            this.camAnim = null;
            this.draw();
            return;
        }
        const dyaw = target.yaw === undefined ? 0 : (((target.yaw - this.yaw + 540) % 360) - 180);
        this.targetZoom = null;
        this.camAnim = {
            start: performance.now(), duration,
            from: {yaw: this.yaw, elevation: this.elevation, zoom: this.zoom, height: this.height,
                   focus: [...this.focus], pan: [...this.pan]},
            to: {
                yaw: this.yaw + dyaw,
                elevation: target.elevation ?? this.elevation,
                zoom: target.zoom ?? this.zoom,
                height: target.height ?? this.height,
                focus: target.focus ?? [...this.focus],
                pan: target.pan ?? [...this.pan],
            },
        };
        this.draw();
    }

    place(recipe, fit = false) {
        if (!this.meshes) return;
        this.lastRecipe = recipe;
        this.chassisScale = recipe.chassis.scale;
        const chain = framesWithParents(recipe,this.meshes);
        const matrices = this.partFrames = chain.frames;
        this.parentFrames = chain.parents;
        const specs = [recipe.chassis, recipe.hull, recipe.turret, recipe.gun, ...recipe.extras];
        for (const batch of this.batches) {
            batch.model = matrices[batch.part];
            const sp = specs[batch.part];
            batch.tint = sp ? [sp.hue ?? 0, sp.sat ?? 1, sp.val ?? 1] : [0, 1, 1];
        }
        this._recomputeBounds(true);
        this.light = null;
        if (fit) this.fit();
        this.draw();
    }

    // Crop against the actual triangle vertices, including off-centre guns and attachments.
    crop(basis, aspect, ortho, padding) {
        const [r,u,b] = basis, v = this.vertices;
        let left=Infinity, right=-Infinity, low=Infinity, high=-Infinity;
        for (let i=0; i<v.length; i+=3) {
            const x = r[0]*v[i] + r[1]*v[i+1] + r[2]*v[i+2];
            const y = u[0]*v[i] + u[1]*v[i+1] + u[2]*v[i+2];
            left = Math.min(left,x);
            right = Math.max(right,x);
            low = Math.min(low,y);
            high = Math.max(high,y);
        }
        const center = plus(plus(times(r,(left+right)*.5),times(u,(low+high)*.5)),times(b,dot(this.center,b)));
        let h = Math.max(.25,(right-left)/aspect,high-low);
        if (!ortho) {
            for (let i=0; i<v.length; i+=3) {
                const x = v[i]-center[0], y = v[i+1]-center[1], z = v[i+2]-center[2];
                const w = Math.abs(r[0]*x + r[1]*y + r[2]*z)/aspect;
                const f = Math.abs(u[0]*x + u[1]*y + u[2]*z);
                const depth = b[0]*x + b[1]*y + b[2]*z;
                h = Math.max(h,2*Math.max(w,f) + depth/1.94);
            }
        }
        return {center,height:h*padding};
    }

    fit(animate = false) {
        if (!this.batches.length) return;
        const c = this.canvas;
        const aspect = c.clientWidth / Math.max(1,c.clientHeight);
        const shot = this.crop(axes(this.yaw,this.elevation),aspect,this.ortho,1.22);
        this.aspect = aspect;
        if (animate && this.focus) {
            this.animateCamera({height: shot.height, focus: shot.center, pan: zero, zoom: 1}, 300);
        } else {
            this.height = shot.height;
            this.focus = shot.center;
            this.pan = zero;
            this.zoom = 1;
            this.draw();
        }
    }

    view(name) {
        const values = {
            home:[-126,19,false], side:[-90,0,true], left:[90,0,true],
            top:[-180,89.99,true], bottom:[-180,-89.99,true], front:[-180,0,true], back:[0,0,true],
        };
        let targetYaw = this.yaw, targetEl = this.elevation;
        if (name === 'flip') {
            targetYaw = (this.yaw + 180) % 360;
            targetEl = -this.elevation;
        } else if (values[name]) {
            [targetYaw, targetEl, this.ortho] = values[name];
        }
        const c = this.canvas;
        const aspect = c.clientWidth / Math.max(1,c.clientHeight);
        const shot = this.crop(axes(targetYaw, targetEl), aspect, this.ortho, 1.22);
        this.aspect = aspect;
        this.animateCamera({yaw: targetYaw, elevation: targetEl, height: shot.height, focus: shot.center, pan: zero, zoom: 1}, 340);
    }

    focusPart(part) {
        const m = this.partFrames?.[part];
        if (!m || !this.batches.length) return;
        const lo = [Infinity,Infinity,Infinity], hi = [-Infinity,-Infinity,-Infinity];
        let any = false;
        for (const batch of this.batches) {
            if (batch.part !== part) continue;
            const bm = batch.model, d = batch.data;
            for (let i = 0; i < d.length; i += 12) {
                for (let j = 0; j < 3; ++j) {
                    const v = bm[j]*d[i] + bm[j+4]*d[i+1] + bm[j+8]*d[i+2] + bm[j+12];
                    lo[j] = Math.min(lo[j], v);
                    hi[j] = Math.max(hi[j], v);
                }
                any = true;
            }
        }
        const focus = any ? times(plus(lo, hi), .5) : [m[12], m[13], m[14]];
        let zoom = this.zoom;
        if (any) {
            const span = Math.max(.8, Math.hypot(hi[0]-lo[0], hi[1]-lo[1], hi[2]-lo[2]));
            zoom = clamp(this.height / (span * 1.45), .5, 6);
        }
        this.animateCamera({focus, pan: zero, zoom}, 320);
    }

    draw() {
        if (this.nextFrame) return;
        this.nextFrame = requestAnimationFrame(() => {
            this.nextFrame = 0;
            this.display();
        });
    }

    display() {
        const c = this.canvas;
        if (!this.batches.length || !c.clientWidth || !c.clientHeight) return;
        let keepAnimating = false;
        const now = performance.now();
        const dt = this.lastFrameAt ? Math.min(.05, (now - this.lastFrameAt) / 1000) : 1 / 60;
        this.lastFrameAt = now;
        if (this.targetZoom !== null) {
            const diff = this.targetZoom - this.zoom;
            if (Math.abs(diff) < .0008) {
                this.zoom = this.targetZoom;
                this.targetZoom = null;
            } else {
                this.zoom += diff * (1 - Math.exp(-dt * 14));
                keepAnimating = true;
            }
        }
        if (this.camAnim) {
            const a = this.camAnim;
            const t = clamp((now - a.start) / a.duration, 0, 1);
            const e = 1 - Math.pow(1 - t, 3);
            const lerp = (u, v) => u + (v - u) * e;
            this.yaw = lerp(a.from.yaw, a.to.yaw);
            this.elevation = lerp(a.from.elevation, a.to.elevation);
            this.zoom = lerp(a.from.zoom, a.to.zoom);
            this.height = lerp(a.from.height, a.to.height);
            this.focus = a.from.focus.map((v, i) => lerp(v, a.to.focus[i]));
            this.pan = a.from.pan.map((v, i) => lerp(v, a.to.pan[i]));
            if (t >= 1) { this.yaw = ((this.yaw % 360) + 360) % 360; this.camAnim = null; }
            else keepAnimating = true;
        }
        if (this.dropAnim) {
            const elapsed = now - this.dropAnim.start;
            if (elapsed >= this.dropAnim.duration + 180) this.dropAnim = null;
            else keepAnimating = true;
        }
        if (this.recoil) {
            const t = (now - this.recoil.start) / 1000;
            if (t >= 0.65) {
                this.recoil = null;
                this.muzzleFlash = null;
                this.applyPreview(0, 0);
            } else {
                const kickZ = this.recoil.kick * Math.exp(-t * 9.5) * Math.sin(Math.min(1, t * 22) * Math.PI * 0.5);
                const rockDeg = this.recoil.rock * Math.exp(-t * 5.4) * Math.sin(t * 14);
                this.applyPreview(kickZ, rockDeg);
                if (t < 0.12 && this.partFrames?.[3]) {
                    const m = this.partFrames[3], [tx, ty, tz] = this.recoil.tip;
                    this.muzzleFlash = {
                        pos: [m[0]*tx + m[4]*ty + m[8]*tz + m[12], m[1]*tx + m[5]*ty + m[9]*tz + m[13], m[2]*tx + m[6]*ty + m[10]*tz + m[14]],
                        alpha: 1 - t / 0.12,
                        radius: this.recoil.radius,
                    };
                } else {
                    this.muzzleFlash = null;
                }
                keepAnimating = true;
            }
        }
        const aspect = c.clientWidth/c.clientHeight, dpr = Math.min(2,window.devicePixelRatio || 1);
        if (Math.abs(aspect-this.aspect) > .01) this.fit();
        const basis = axes(this.yaw,this.elevation);
        const h = this.height/this.zoom;
        const center = plus(this.focus,this.pan);
        const dist = h * (this.ortho ? 4 : 1.94);
        const view = camera(basis,center,h,aspect,this.ortho,dist);
        this.lastCamera = {
            ...view, right:basis[0], up:basis[1], back:basis[2],
            center, height:h, aspect, ortho:this.ortho, dist,
            w:c.clientWidth, h:c.clientHeight,
        };
        this.render(Math.round(c.clientWidth*dpr),Math.round(c.clientHeight*dpr),view,false);
        this.onRender?.();
        if (keepAnimating) this.draw();
    }

    project(p) {
        const cam = this.lastCamera;
        if (!cam) return null;
        const m = cam.vp;
        const x = m[0]*p[0] + m[4]*p[1] + m[8]*p[2] + m[12];
        const y = m[1]*p[0] + m[5]*p[1] + m[9]*p[2] + m[13];
        const z = m[2]*p[0] + m[6]*p[1] + m[10]*p[2] + m[14];
        const w = m[3]*p[0] + m[7]*p[1] + m[11]*p[2] + m[15];
        if (w <= 1e-5) return null;
        return [(x/w*.5+.5)*cam.w, (.5-y/w*.5)*cam.h, z/w, w];
    }

    ray(clientX, clientY) {
        const cam = this.lastCamera;
        if (!cam) return null;
        const rect = this.canvas.getBoundingClientRect();
        const nx = (clientX - rect.left) / Math.max(1, rect.width) * 2 - 1;
        const ny = 1 - (clientY - rect.top) / Math.max(1, rect.height) * 2;
        const halfH = cam.height * .5, halfW = halfH * cam.aspect;
        const offset = plus(times(cam.right, nx * halfW), times(cam.up, ny * halfH));
        if (cam.ortho) {
            return {origin: plus(cam.eye, offset), dir: times(cam.back, -1)};
        }
        const target = plus(cam.center, offset);
        const d = plus(target, times(cam.eye, -1));
        const len = Math.hypot(...d) || 1;
        return {origin: cam.eye, dir: times(d, 1/len)};
    }

    pickPart(clientX, clientY) {
        const r = this.ray(clientX, clientY);
        if (!r || !this.batches.length) return -1;
        const {origin: o, dir: d} = r;
        let bestT = Infinity, bestPart = -1;
        const eps = 1e-6;
        for (const batch of this.batches) {
            const m = batch.model, v = batch.data, idx = batch.indices;
            if (!m || !idx) continue;
            for (let i = 0; i < idx.length; i += 3) {
                const i0 = idx[i]*12, i1 = idx[i+1]*12, i2 = idx[i+2]*12;
                const a0 = m[0]*v[i0]+m[4]*v[i0+1]+m[8]*v[i0+2]+m[12];
                const a1 = m[1]*v[i0]+m[5]*v[i0+1]+m[9]*v[i0+2]+m[13];
                const a2 = m[2]*v[i0]+m[6]*v[i0+1]+m[10]*v[i0+2]+m[14];
                const b0 = m[0]*v[i1]+m[4]*v[i1+1]+m[8]*v[i1+2]+m[12];
                const b1 = m[1]*v[i1]+m[5]*v[i1+1]+m[9]*v[i1+2]+m[13];
                const b2 = m[2]*v[i1]+m[6]*v[i1+1]+m[10]*v[i1+2]+m[14];
                const c0 = m[0]*v[i2]+m[4]*v[i2+1]+m[8]*v[i2+2]+m[12];
                const c1 = m[1]*v[i2]+m[5]*v[i2+1]+m[9]*v[i2+2]+m[13];
                const c2 = m[2]*v[i2]+m[6]*v[i2+1]+m[10]*v[i2+2]+m[14];
                const e10 = b0-a0, e11 = b1-a1, e12 = b2-a2;
                const e20 = c0-a0, e21 = c1-a1, e22 = c2-a2;
                const p0 = d[1]*e22 - d[2]*e21, p1 = d[2]*e20 - d[0]*e22, p2 = d[0]*e21 - d[1]*e20;
                const det = e10*p0 + e11*p1 + e12*p2;
                if (Math.abs(det) < eps) continue;
                const inv = 1 / det;
                const t0 = o[0]-a0, t1 = o[1]-a1, t2 = o[2]-a2;
                const u = (t0*p0 + t1*p1 + t2*p2) * inv;
                if (u < 0 || u > 1) continue;
                const q0 = t1*e12 - t2*e11, q1 = t2*e10 - t0*e12, q2 = t0*e11 - t1*e10;
                const vv = (d[0]*q0 + d[1]*q1 + d[2]*q2) * inv;
                if (vv < 0 || u + vv > 1) continue;
                const t = (e20*q0 + e21*q1 + e22*q2) * inv;
                if (t > 0 && t < bestT) {
                    bestT = t;
                    bestPart = batch.part;
                }
            }
        }
        return bestPart;
    }

    capture(current = false) {
        if (!this.batches.length || this.gl.isContextLost()) throw Error('WebGL 2');
        const snap = (w,h,basis,ortho) => {
            const aspect = w/h;
            let view;
            if (basis) {
                const fit = this.crop(basis,aspect,ortho,1.065);
                view = camera(basis,fit.center,fit.height,aspect,ortho);
            } else {
                view = carouselCamera(this.vertices,this.gunStart,this.gunEnd,this.chassisScale,aspect);
            }
            this.render(w,h,view,true,!basis);
            return this.canvas.toDataURL('image/png');
        };
        try {
            const pose = current ? axes(this.yaw,this.elevation) : null;
            return {icon:snap(960,600,pose,this.ortho),
                    hudIcon:snap(608,192,axes(90,1),true)};
        } finally {
            this.display();
        }
    }

    render(w, h, view, icon, portrait = false) {
        const gl = this.gl, c = this.canvas;
        if (c.width !== w) c.width = w;
        if (c.height !== h) c.height = h;
        gl.enable(gl.DEPTH_TEST);
        gl.disable(gl.BLEND);
        if (!this.light || this.iconLight !== portrait) {
            this.iconLight = portrait;
            this.lightAxes = portrait ? axes(137,53) : axes(-157,52);
            this.light = camera(this.lightAxes,this.center,Math.hypot(...this.dimensions)*1.25,1,true);
            const shadow = this.shadow, s = this.depthShader;
            gl.bindFramebuffer(gl.FRAMEBUFFER,shadow.buffer);
            gl.viewport(0,0,shadow.size,shadow.size);
            gl.clear(gl.DEPTH_BUFFER_BIT);
            gl.enable(gl.POLYGON_OFFSET_FILL);
            gl.polygonOffset(1.7,2);
            gl.useProgram(s.p);
            gl.uniformMatrix4fv(s.vp,false,this.light.vp);
            this.models(s,1);
            gl.disable(gl.POLYGON_OFFSET_FILL);
            gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        }
        gl.viewport(0,0,w,h);
        const useDof = !icon && !portrait && this.lastCamera;
        if (useDof && (!this.sceneFbo || this.sceneFbo.w !== w || this.sceneFbo.h !== h)) {
            if (this.sceneFbo) {
                gl.deleteTexture(this.sceneFbo.colorTex);
                gl.deleteTexture(this.sceneFbo.depthTex);
                gl.deleteFramebuffer(this.sceneFbo.buffer);
            }
            this.sceneFbo = sceneTarget(gl, w, h);
        }
        const fbo = useDof ? this.sceneFbo : null;
        gl.bindFramebuffer(gl.FRAMEBUFFER, fbo ? fbo.buffer : null);
        gl.clearColor(0,0,0,0);
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        const s = this.shader;
        gl.useProgram(s.p);
        gl.uniformMatrix4fv(s.vp,false,view.vp);
        gl.uniformMatrix4fv(s.lightVP,false,this.light.vp);
        gl.uniform3fv(s.lightDir,this.lightAxes[2]);
        gl.uniform3fv(s.eye,view.eye);
        gl.uniform3fv(s.bounds,this.footprint);
        gl.uniform3fv(s.center,this.contact);
        gl.uniform1f(s.icon,icon ? 1 : 0);
        gl.uniform1f(s.portraitHeight,portrait ? h : 0);
        gl.activeTexture(gl.TEXTURE3);
        gl.bindTexture(gl.TEXTURE_2D,this.shadow.tex);
        gl.uniform1i(s.floorMode,0);
        this.models(s,3, !icon);
        if (this.grid && !icon && this.elevation > .01) {
            gl.uniform1i(s.floorMode,1);
            gl.uniform1f(s.trackScroll,0);
            gl.uniformMatrix4fv(s.model,false,identity);
            gl.bindVertexArray(this.floor.vao);
            gl.drawElements(gl.TRIANGLES,this.floor.count,gl.UNSIGNED_INT,0);
        }
        if (fbo) {
            gl.bindFramebuffer(gl.FRAMEBUFFER, null);
            gl.disable(gl.DEPTH_TEST);
            gl.clearColor(0,0,0,0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            const d = this.dofShader, cam = this.lastCamera;
            const n = Math.min(.075, .03 * cam.dist), f = cam.dist + Math.max(100, 8 * cam.height);
            const focusDist = Math.max(.5, Math.hypot(
                this.center[0] - cam.eye[0], this.center[1] - cam.eye[1], this.center[2] - cam.eye[2]));
            const span = Math.max(2.5, Math.hypot(...this.dimensions) * .55);
            gl.useProgram(d.p);
            gl.uniform2f(d.texel, 1/w, 1/h);
            gl.uniform1f(d.nearP, n);
            gl.uniform1f(d.farP, f);
            gl.uniform1f(d.focusDist, focusDist);
            gl.uniform1f(d.focusRange, span);
            gl.uniform1f(d.orthoFlag, cam.ortho ? 1 : 0);
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, fbo.colorTex);
            gl.activeTexture(gl.TEXTURE1);
            gl.bindTexture(gl.TEXTURE_2D, fbo.depthTex);
            gl.bindVertexArray(this.dofVao);
            gl.drawArrays(gl.TRIANGLES, 0, 3);
        }
        gl.bindVertexArray(null);
    }

    models(shader, textureCount, allowAnim = false) {
        const gl = this.gl;
        const anim = allowAnim ? this.dropAnim : null;
        const now = anim ? performance.now() : 0;
        for (const batch of this.batches) {
            let model = batch.model;
            if (anim) {
                const delay = Math.min(batch.part, 4) * 42;
                const t = clamp((now - anim.start - delay) / anim.duration, 0, 1);
                if (t < 1) {
                    const c1 = 1.35, c3 = c1 + 1;
                    const ease = 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
                    const lift = (1 - ease) * .65;
                    model = [...batch.model];
                    model[13] += lift;
                }
            }
            gl.uniformMatrix4fv(shader.model,false,model);
            if (shader.trackScroll) {
                gl.uniform1f(shader.trackScroll, batch.isTrack ? this.preview.trackScroll : 0);
            }
            if (shader.tint) {
                gl.uniform3fv(shader.tint, batch.tint || [0, 1, 1]);
            }
            for (let i=0; i<textureCount; ++i) {
                gl.activeTexture(gl.TEXTURE0+i);
                gl.bindTexture(gl.TEXTURE_2D,batch.maps[i]);
            }
            gl.bindVertexArray(batch.vao);
            gl.drawElements(gl.TRIANGLES,batch.count,gl.UNSIGNED_INT,0);
        }
    }
}
