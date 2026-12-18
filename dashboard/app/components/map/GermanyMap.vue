<script setup lang="ts">
import germany from '~/assets/geo/germany.json'

interface City {
  city: string
  count: number
  lat: number
  lon: number
}
const props = defineProps<{ cityData: City[], pending: boolean }>()
const selected = ref<City | null>(null)
const hovered = ref<City | null>(null)
const panel = ref<HTMLElement>()
watch(selected, () => panel.value?.scrollTo(0, 0))

const stage = ref<SVGSVGElement>()
const width = ref(0)
const height = ref(0)
const rotation = ref(0)
const tilt = ref(0.52)
const zoom = ref(1)
const offset = reactive({ x: 0, y: 0 })
const total = computed(() => props.cityData.reduce((sum, c) => sum + c.count, 0))
const peak = computed(() => Math.max(1, ...props.cityData.map(c => c.count)))

onMounted(() => {
  const observer = new ResizeObserver(([entry]) => {
    if (!entry) return
    width.value = entry.contentRect.width
    height.value = entry.contentRect.height
  })
  if (stage.value) observer.observe(stage.value)
  onBeforeUnmount(() => observer.disconnect())
})

// Local equirectangular projection, corrected for longitude at 51° north.
const x = (lon: number) => (lon - 10.45) * 0.63
const y = (lat: number) => 51.16 - lat
const outline = germany.features.flatMap(feature => feature.geometry.coordinates.map(([ring]) => {
  if (!ring) return ''
  const points = ring.map(([lon, lat]) => {
    if (lon === undefined || lat === undefined) throw new Error('Invalid map coordinate')
    return `${x(lon).toFixed(4)},${y(lat).toFixed(4)}`
  })
  return 'M' + points.join('L') + 'Z'
})).join('')

// Share a single orthographic transform between the ground and the pins.
const plane = computed<[number, number, number, number, number, number]>(() => {
  const scale = Math.min(width.value / 6.8, height.value / 8.3) * zoom.value
  const cos = scale * Math.cos(rotation.value)
  const sin = scale * Math.sin(rotation.value)
  const pitch = Math.cos(tilt.value)
  return [cos, sin * pitch, -sin, cos * pitch, width.value / 2 + offset.x, height.value * 0.50 + offset.y]
})
const pins = computed(() => {
  const [a, b, c, d, tx, ty] = plane.value
  return props.cityData.map(city => {
    const px = x(city.lon), py = y(city.lat)
    const base = b * px + d * py + ty
    const rise = 4 + Math.sin(tilt.value) * height.value * 0.32 * city.count / peak.value
    return { city, cx: a * px + c * py + tx, base, top: base - rise }
  })
})
const active = computed(() => hovered.value ?? selected.value)
const activePin = computed(() => pins.value.find(p => p.city.city === active.value?.city))

// Keep labels out of neighbouring markers and each other's way.
const labels = computed(() => {
  const placed: { name: string, left: number, top: number, size: number }[] = []
  for (const p of pins.value.slice(0, 8)) {
    const size = p.city.city.length * 7 + 10
    const top = p.top - 9
    for (const left of [p.cx + 9, p.cx - size - 9]) {
      if (left < 0 || left + size > width.value || top < 0) continue
      if (pins.value.some(q => q.cx > left - 6 && q.cx < left + size + 6 && q.base > top - 5 && q.top < top + 23)) continue
      if (placed.some(l => Math.abs(l.top - top) < 20 && l.left < left + size && left < l.left + l.size)) continue
      placed.push({ name: p.city.city, left, top, size })
      break
    }
  }
  return placed
})

function hit(event: PointerEvent) {
  if (!stage.value) return null
  const rect = stage.value.getBoundingClientRect()
  const px = event.clientX - rect.left, py = event.clientY - rect.top
  let best = event.pointerType === 'touch' ? 18 : 10
  let match: City | null = null
  for (const pin of pins.value) {
    const dx = px - pin.cx
    const cap = Math.hypot(dx, py - pin.top)
    const stem = Math.hypot(dx, Math.max(pin.top - py, 0, py - pin.base))
    const distance = Math.min(cap, stem + 2)
    if (distance < best) {
      match = pin.city
      best = distance
    }
  }
  const label = labels.value.find(l => px >= l.left && px <= l.left + l.size && py >= l.top && py <= l.top + 18)
  return label ? props.cityData.find(c => c.city === label.name) ?? null : match
}

const drag = ref<{ start: PointerEvent, moved: boolean } | null>(null)
function down(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) return
  stage.value?.setPointerCapture(event.pointerId)
  drag.value = { start: event, moved: false }
}
function move(event: PointerEvent) {
  if (!event.isPrimary) return
  if (!drag.value) {
    hovered.value = hit(event)
    return
  }
  const { start } = drag.value
  if (!drag.value.moved && Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) < 5) return
  drag.value.moved = true
  hovered.value = null
  if (zoom.value > 1 || start.shiftKey) {
    offset.x += event.clientX - start.clientX
    offset.y += event.clientY - start.clientY
  } else {
    rotation.value += (event.clientX - start.clientX) * 0.008
    tilt.value = Math.max(0, Math.min(1.2, tilt.value + (event.clientY - start.clientY) * 0.006))
  }
  drag.value.start = event
}
function up(event: PointerEvent) {
  if (!event.isPrimary || !drag.value) return
  if (!drag.value.moved) {
    const city = hit(event)
    selected.value = city?.city === selected.value?.city ? null : city
  }
  drag.value = null
  hovered.value = null
}
function magnify(factor: number, px = 0, py = 0) {
  const next = Math.min(6, Math.max(1, zoom.value * factor))
  offset.x = next === 1 ? 0 : px + (offset.x - px) * next / zoom.value
  offset.y = next === 1 ? 0 : py + (offset.y - py) * next / zoom.value
  zoom.value = next
  hovered.value = null
}
function reset() {
  magnify(0)
  rotation.value = 0
  tilt.value = 0.52
}
</script>

<template>
  <div class="city-map absolute inset-0 font-mono" @keydown.esc="selected = null">
    <h2 class="absolute left-4 top-4 uppercase text-[10px] tracking-widest text-ink-light">DE · Jobs</h2>
    <div class="relative min-h-0 min-w-0 overflow-hidden">
      <svg ref="stage" class="absolute inset-0 size-full touch-none select-none" aria-label="Job distribution in Germany"
        :style="{ cursor: drag?.moved ? 'grabbing' : hovered ? 'pointer' : 'grab' }"
        @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="drag = null; hovered = null"
        @pointerleave="hovered = null" @wheel.prevent="magnify(Math.exp(-$event.deltaY * 0.002), $event.offsetX - width / 2, $event.offsetY - height * 0.50)">
        <defs>
          <path id="de-land" :d="outline" vector-effect="non-scaling-stroke" />
          <pattern id="de-grid" width="0.63" height="1" patternUnits="userSpaceOnUse">
            <path d="M0 .99V0H.63" fill="none" stroke="#cbdad9" stroke-width=".014" />
          </pattern>
        </defs>
        <g pointer-events="none">
          <g :transform="`matrix(${plane.join(' ')})`">
            <use href="#de-land" fill="#e5efee" stroke="#789694" stroke-width="1.2" />
            <use href="#de-land" fill="url(#de-grid)" />
          </g>
          <g v-for="p in pins" :key="p.city.city" :color="active?.city === p.city.city ? 'var(--color-accent)' : '#146268'">
            <ellipse :cx="p.cx" :cy="p.base" rx="6" ry="3" fill="currentColor" opacity=".22" />
            <line :x1="p.cx" :x2="p.cx" :y1="p.base" :y2="p.top" stroke="currentColor" stroke-width="3" />
            <circle :data-city="p.city.city" :cx="p.cx" :cy="p.top" r="4.5" fill="currentColor" stroke="white" stroke-width="1.5" />
          </g>
          <g v-for="label in labels" :key="label.name" :transform="`translate(${label.left} ${label.top})`">
            <text x="4" y="13" font-size="11" fill="#183638" stroke="#f9fcfb" stroke-width="3" paint-order="stroke" class="capitalize">{{ label.name }}</text>
          </g>
          <circle v-if="activePin" :cx="activePin.cx" :cy="activePin.top" r="8" fill="none" stroke="var(--color-accent)" stroke-width="2" />
        </g>
      </svg>
      <div v-if="hovered && activePin" role="tooltip" class="absolute pointer-events-none max-w-48 bg-ink text-white py-2 px-3 text-xs capitalize"
        :style="{ left: `${Math.max(4, Math.min(width - 180, activePin.cx - 65))}px`, top: `${activePin.top < 48 ? activePin.base + 12 : activePin.top - 47}px` }">
        {{ hovered.city }} · {{ hovered.count }} {{ hovered.count === 1 ? 'job' : 'jobs' }}
      </div>
      <div class="controls absolute bottom-3 left-3 flex bg-white">
        <button aria-label="Zoom out" @click="magnify(0.7)">−</button>
        <button aria-label="Zoom in" @click="magnify(1.5)">+</button>
        <button aria-label="Reset map" @click="reset">↺</button>
      </div>
      <p class="absolute bottom-5 right-3 text-[10px] text-ink-light pointer-events-none">Drag to {{ zoom > 1 ? 'pan' : 'rotate' }}</p>
    </div>
    <aside ref="panel" class="bg-white min-h-0 overflow-y-auto p-4 text-xs" aria-label="City statistics">
      <select v-model="selected" aria-label="Choose city" class="w-full border border-ink-ghost p-2 capitalize bg-white mb-4">
        <option :value="null">All mapped cities</option>
        <option v-for="city in cityData" :key="city.city" :value="city">{{ city.city }} · {{ city.count }}</option>
      </select>
      <CityStats v-if="selected" :key="selected.city" :city="selected.city" :count="selected.count" @close="selected = null" />
      <template v-else>
        <h3 class="text-xl font-semibold">{{ total.toLocaleString('en-US') }} jobs</h3>
        <p class="text-ink-light my-2">{{ pending ? 'Loading cities…' : `${cityData.length} cities · Germany` }}</p>
        <p class="mb-3 text-ink-light text-[11px]">Bar height shows active jobs. Select a city for salary details.</p>
        <button v-for="city in cityData" :key="city.city" class="rank relative flex justify-between w-full py-2.5 capitalize cursor-pointer"
          :class="{ 'text-accent': active?.city === city.city }" @mouseenter="hovered = city" @mouseleave="hovered = null"
          @click="selected = city; hovered = null">
          {{ city.city }} <b>{{ city.count }}</b>
          <span class="absolute bottom-0 h-0.5 bg-current" :style="{ width: `${100 * city.count / peak}%` }" />
        </button>
      </template>
    </aside>
  </div>
</template>

<style scoped>
.city-map {
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(244px, 31%, 310px);
  padding-top: 44px;
  background: radial-gradient(#dce4e4 0.8px, transparent 1px) 0 0 / 16px 16px, #fafcfc;
}
aside { border: 1px solid #dce4e4; margin: 0 10px 10px 0; scrollbar-width: thin; }
.rank { border-bottom: 1px solid #edf2f2; color: #146268; }
.rank.text-accent, .rank:hover { color: var(--color-accent); }
.controls button { border: 1px solid #ccd6d6; width: 32px; height: 32px; cursor: pointer; }
.controls button:hover { background: #e5efee; }
@container (max-width: 650px) {
  .city-map { grid-template-columns: 1fr; grid-template-rows: 56% 44%; }
  aside { margin-left: 10px; }
}
</style>
