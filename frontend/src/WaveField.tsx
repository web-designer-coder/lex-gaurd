import { Canvas, useFrame } from '@react-three/fiber'
import { Component, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import * as THREE from 'three'

type FieldInput = { x: number; y: number; active: boolean; click: number }

// Use the same two sweeps for the animated mesh and the reduced-motion drawing.
// Coordinates run from 0 to 1, with the origin at the top left of the field.
const rows = 72, segments = 220
const fieldRadius = 2.7, fieldForce = 0.9, fieldSwell = 1.0
function heightAt(x: number, depth: number, layer: number) {
  const bell = (center: number, width: number) => Math.exp(-(((x - center) / width) ** 2))
  if (layer === 0) {
    return .74 + .34 * depth + .095 * Math.sin(9 * x + 3.8 * depth - 1.5)
      - (.45 + .12 * Math.sin(depth * Math.PI)) * bell(.77 + .25 * depth, .15 + depth * .09)
  }
  return .8 + .28 * depth + .105 * Math.sin(10 * x - 4 * depth + 1.1)
    - (.26 + .04 * depth) * bell(.58 + .48 * depth, .13 + depth * .08)
}

const vertexShader = `
uniform float uTime;
uniform float uAspect;
uniform float uScroll;
uniform vec2 uPointer;
uniform vec2 uClick;
uniform float uClickAge;
uniform float uActive;
uniform float uRadius;
uniform float uForce;
uniform float uSwell;
varying float vLight;
varying float vDepth;
varying float vX;
void main() {
  vec2 p = position.xy;
  float depth = position.z;
  float phase = uTime * 0.34 + uScroll * 0.8;
  float crest = sin(p.x * 4.0 + depth * 4.6 - phase);
  float fold = sin(p.x * 8.0 - depth * 3.2 + phase * 0.68);
  p.y += uSwell * (0.081 * crest + 0.044 * fold);
  p.x += 0.036 * sin(depth * 3.7 + phase * 0.73);
  vec2 delta = (p - uPointer) * vec2(uAspect, 1.0);
  float influence = (1.0 - smoothstep(0.0, uRadius * 0.25, length(delta))) * uActive;
  p.x += tanh(delta.x * 12.0) * influence * uForce * 0.12 / uAspect;
  p.y += tanh(delta.y * 12.0) * influence * uForce * 0.13;
  float distanceToClick = length((p - uClick) * vec2(uAspect, 1.0));
  float ringOffset = (distanceToClick - uClickAge * 0.7) * 17.0;
  float ring = exp(-ringOffset * ringOffset)
               * exp(-uClickAge * 1.8);
  p.y += ring * 0.14;
  vLight = clamp(0.54 + 0.23 * crest + 0.18 * fold + influence * 0.6 + ring, 0.0, 1.0);
  vDepth = depth;
  vX = p.x;
  gl_Position = vec4(p, 0.0, 1.0);
}`

const fragmentShader = `
varying float vLight;
varying float vDepth;
varying float vX;
void main() {
  float depth = fract(vDepth);
  vec3 sage = vec3(0.46, 0.78, 0.69);
  vec3 brass = vec3(0.96, 0.79, 0.51);
  float sheen = smoothstep(0.05, 0.95, sin(4.5 * vX - 3.1 * depth));
  vec3 color = mix(sage, brass, vDepth < 1.0 ? 0.35 + 0.65 * sheen : 0.22 * sheen);
  float alpha = (0.28 + vLight * 0.62) * (1.0 - smoothstep(0.32, 1.0, depth));
  gl_FragColor = vec4(color, alpha);
}`

function Lines({ input }: { input: React.RefObject<FieldInput> }) {
  const material = useRef<THREE.ShaderMaterial>(null)
  const lastClick = useRef(0)
  const clickTime = useRef(-100)
  const geometry = useMemo(() => {
    const vertices: number[] = []
    for (const layer of [0, 1]) {
      for (let row = 0; row < rows; row++) {
        const d = row / rows
        for (let col = 0; col <= segments; col++) {
          const x = col / segments * 1.24 - .12
          const y = 1 - 2 * heightAt(x, d, layer)
          // Interior vertices are shared by two consecutive line segments.
          vertices.push(2 * x - 1, y, d + layer)
          if (col > 0 && col < segments) vertices.push(2 * x - 1, y, d + layer)
        }
      }
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3))
    return g
  }, [])
  const uniforms = useMemo(() => ({
    uTime: { value: 0 }, uAspect: { value: 1 }, uScroll: { value: 0 },
    uPointer: { value: new THREE.Vector2() }, uClick: { value: new THREE.Vector2() },
    uClickAge: { value: 100 }, uActive: { value: 0 },
    uRadius: { value: fieldRadius }, uForce: { value: fieldForce }, uSwell: { value: fieldSwell },
  }), [])
  useEffect(() => () => geometry.dispose(), [geometry])
  useFrame(({ size }, delta) => {
    if (!material.current) return
    const u = material.current.uniforms, state = input.current
    u.uTime.value += Math.min(delta, .05)
    u.uAspect.value = size.width / Math.max(size.height, 1)
    u.uScroll.value = THREE.MathUtils.lerp(u.uScroll.value, window.scrollY / Math.max(window.innerHeight, 1), 0.08)
    u.uPointer.value.set(state.x, state.y)
    u.uActive.value = THREE.MathUtils.lerp(u.uActive.value, state.active ? 1 : 0, 0.08)
    if (state.click !== lastClick.current) {
      lastClick.current = state.click
      clickTime.current = u.uTime.value
      u.uClick.value.set(state.x, state.y)
    }
    u.uClickAge.value = u.uTime.value - clickTime.current
  })
  return <lineSegments geometry={geometry}><shaderMaterial ref={material} vertexShader={vertexShader}
    fragmentShader={fragmentShader} uniforms={uniforms} transparent depthWrite={false} /></lineSegments>
}

function StaticField() {
  const paths = useMemo(() => Array.from({ length: rows * 2 }, (_, row) => {
    const depth = (row % rows) / rows
    return Array.from({ length: segments + 1 }, (_, col) => {
      const x = col / segments
      const y = heightAt(x, depth, Math.floor(row / rows))
      return `${col ? 'L' : 'M'}${(1200 * x).toFixed(1)},${(600 * y).toFixed(1)}`
    }).join(' ')
  }), [])
  return <svg className="static-field" viewBox="0 0 1200 600" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="field-ink"><stop stopColor="#88b5a8" /><stop offset=".75" stopColor="#eed19b" />
      <stop offset="1" stopColor="#81c3ae" /></linearGradient></defs>
    {paths.map((d, i) => <path key={i} d={d} fill="none" stroke={i < rows ? 'url(#field-ink)' : '#81c3ae'}
      strokeOpacity={.75 * (1 - (i % rows) / rows)} strokeWidth=".85" vectorEffect="non-scaling-stroke" />)}
  </svg>
}

class FieldBoundary extends Component<{ children: ReactNode; onFailure: () => void }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch() { this.props.onFailure() }
  render() { return this.state.failed ? <StaticField /> : this.props.children }
}

export function WaveField({ variant = 'landing' }: { variant?: 'landing' | 'login' }) {
  const [reduced, setReduced] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [unavailable, setUnavailable] = useState(false)
  const field = useRef<HTMLDivElement>(null)
  const input = useRef<FieldInput>({ x: 0, y: 0, active: false, click: 0 })
  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const change = () => setReduced(media.matches)
    const locate = (e: PointerEvent) => {
      const bounds = field.current?.getBoundingClientRect()
      if (!bounds) return
      input.current.x = (e.clientX - bounds.left) / bounds.width * 2 - 1
      input.current.y = 1 - (e.clientY - bounds.top) / bounds.height * 2
      input.current.active = e.pointerType !== 'touch'
    }
    const click = (e: PointerEvent) => { locate(e); input.current.click++ }
    const leave = () => { input.current.active = false }
    media.addEventListener('change', change)
    window.addEventListener('pointermove', locate, { passive: true })
    window.addEventListener('pointerdown', click, { passive: true })
    document.documentElement.addEventListener('pointerleave', leave)
    return () => {
      media.removeEventListener('change', change)
      window.removeEventListener('pointermove', locate)
      window.removeEventListener('pointerdown', click)
      document.documentElement.removeEventListener('pointerleave', leave)
    }
  }, [])
  return (
    <div ref={field} className={`ambient-field ambient-${variant}`} aria-hidden="true">
      {reduced || unavailable ? <StaticField /> : <FieldBoundary onFailure={() => setUnavailable(true)}><Canvas frameloop="always"
        dpr={[1, 1.5]} fallback={<StaticField />}
        onCreated={({ gl }) => gl.domElement.addEventListener('webglcontextlost', () => setUnavailable(true), { once: true })}>
        <Lines input={input} />
      </Canvas></FieldBoundary>}
    </div>
  )
}
