export type GarmentDesign = {
  fit: 'regular' | 'slim' | 'oversized'
  length_delta_cm: number
  sleeve_delta_cm: number
  color: string | null
  pattern: 'original' | 'denim' | 'camouflage'
}

export const defaultDesign: GarmentDesign = {
  fit: 'regular', length_delta_cm: 0, sleeve_delta_cm: 0, color: null, pattern: 'original',
}

export type DesignResult = {
  provider: 'local' | 'gemini'
  design: GarmentDesign
  changed: boolean
  summary: string
  unsupported: string[]
}
