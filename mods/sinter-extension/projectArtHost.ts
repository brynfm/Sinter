'use strict'

// Accept only the client's 192x192 RGBA8, non-interlaced PNG with one IDAT and no metadata.
const { inflateSync }: typeof import('node:zlib') = require('node:zlib')
const prefix = 'data:image/png;base64,'
const header = Buffer.from('89504e470d0a1a0a0000000d49484452000000c0000000c0080600000052dc6c07', 'hex')
const end = Buffer.from('0000000049454e44ae426082', 'hex')
const maxData = 160 * 1024
const stride = 1 + 192 * 4
const rawSize = 192 * stride

function validThumbnail(value: unknown): boolean {
  if (typeof value !== 'string' || !value.startsWith(prefix) ||
      value.length > prefix.length + 4 * Math.ceil((maxData + 57) / 3)) return false
  try {
    const encoded = value.slice(prefix.length)
    const png = Buffer.from(encoded, 'base64')
    if (png.length <= 57 || png.length > maxData + 57 || png.toString('base64') !== encoded ||
        !png.subarray(0, 33).equals(header) || !png.subarray(-12).equals(end) ||
        png.readUInt32BE(33) !== png.length - 57 || png.readUInt32BE(37) !== 0x49444154) return false
    let crc = -1
    for (const byte of png.subarray(37, -16)) {
      crc ^= byte
      for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
    }
    if ((~crc >>> 0) !== png.readUInt32BE(png.length - 16)) return false
    const data = png.subarray(41, -16)
    const { buffer, engine } = inflateSync(data, { maxOutputLength: rawSize, info: true }) as unknown as
      { buffer: Buffer; engine: { bytesWritten: number } }
    if (buffer.length !== rawSize || engine.bytesWritten !== data.length) return false
    for (let i = 0; i < rawSize; i += stride) if (buffer[i] !== 0) return false
    return true
  } catch {
    return false
  }
}

export type ProjectArtApi = { validThumbnail: typeof validThumbnail }
module.exports = { validThumbnail }
