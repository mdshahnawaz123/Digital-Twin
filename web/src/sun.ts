import * as THREE from "three";

export interface SunPosition {
  azimuth: number; // degrees clockwise from North: 0 = N, 90 = E, 180 = S, 270 = W
  elevation: number; // degrees above horizon (apparent elevation with atmospheric refraction)
}

export interface SunTimes {
  sunrise: Date;
  solarNoon: Date;
  sunset: Date;
  goldenHour: Date; // evening golden hour start (solar elevation ≈ 6°)
}

const TO_RAD = Math.PI / 180.0;
const TO_DEG = 180.0 / Math.PI;

function getJulianCentury(dateUTC: Date): number {
  const jd = 2440587.5 + dateUTC.getTime() / 86400000.0;
  return (jd - 2451545.0) / 36525.0;
}

function solarConstants(jc: number): {
  l0: number;
  m: number;
  e: number;
  dec: number;
  eqTime: number;
} {
  const l0 = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360.0;
  const m = 357.52911 + jc * (35999.05029 - 0.0001537 * jc);
  const e = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc);

  const mRad = m * TO_RAD;
  const c =
    Math.sin(mRad) * (1.914602 - jc * (0.004817 + 0.000014 * jc)) +
    Math.sin(2.0 * mRad) * (0.019993 - 0.000101 * jc) +
    Math.sin(3.0 * mRad) * 0.000289;

  const o = l0 + c;
  const omega = 125.04 - 1934.136 * jc;
  const lambda = o - 0.00569 - 0.00478 * Math.sin(omega * TO_RAD);

  const seconds = 21.448 - jc * (46.8150 + jc * (0.00059 - jc * 0.001813));
  const obliq0 = 23.0 + (26.0 + seconds / 60.0) / 60.0;
  const obliq = obliq0 + 0.00256 * Math.cos(omega * TO_RAD);

  const sinDec = Math.sin(obliq * TO_RAD) * Math.sin(lambda * TO_RAD);
  const dec = Math.asin(sinDec) * TO_DEG;

  const y = Math.tan((obliq * TO_RAD) / 2.0) ** 2;
  const l0Rad = l0 * TO_RAD;
  const eqTime =
    4.0 *
    TO_DEG *
    (y * Math.sin(2.0 * l0Rad) -
      2.0 * e * Math.sin(mRad) +
      4.0 * e * y * Math.sin(mRad) * Math.cos(2.0 * l0Rad) -
      0.5 * (y ** 2) * Math.sin(4.0 * l0Rad) -
      1.25 * (e ** 2) * Math.sin(2.0 * mRad));

  return { l0, m, e, dec, eqTime };
}

/**
 * Calculate the Sun's position (azimuth and apparent elevation) using the NOAA Solar Calculator algorithm.
 *
 * @param dateUTC Date object in UTC
 * @param lat Latitude in decimal degrees (-90 to +90)
 * @param lon Longitude in decimal degrees (-180 to +180)
 */
export function sunPosition(dateUTC: Date, lat: number, lon: number): SunPosition {
  const jc = getJulianCentury(dateUTC);
  const { dec, eqTime } = solarConstants(jc);

  const timeOffset = eqTime + 4.0 * lon;
  const hours =
    dateUTC.getUTCHours() +
    dateUTC.getUTCMinutes() / 60.0 +
    dateUTC.getUTCSeconds() / 3600.0 +
    dateUTC.getUTCMilliseconds() / 3600000.0;
  let tst = (hours * 60.0 + timeOffset) % 1440.0;
  if (tst < 0) tst += 1440.0;

  const ha = tst / 4.0 - 180.0;

  const latRad = lat * TO_RAD;
  const decRad = dec * TO_RAD;
  const haRad = ha * TO_RAD;

  let cosZenith =
    Math.sin(latRad) * Math.sin(decRad) +
    Math.cos(latRad) * Math.cos(decRad) * Math.cos(haRad);
  cosZenith = Math.max(-1.0, Math.min(1.0, cosZenith));
  const zenith = Math.acos(cosZenith) * TO_DEG;
  const elevation = 90.0 - zenith;

  // Atmospheric refraction correction
  let refr = 0.0;
  if (elevation > 85.0) {
    refr = 0.0;
  } else if (elevation > 5.0) {
    const te = Math.tan(elevation * TO_RAD);
    refr = 58.1 / te - 0.07 / (te ** 3) + 0.000086 / (te ** 5);
  } else if (elevation > -0.575) {
    refr =
      1735.0 +
      elevation *
        (-518.2 + elevation * (103.4 + elevation * (-12.79 + elevation * 0.711)));
  } else {
    refr = -20.772 / Math.tan(elevation * TO_RAD);
  }
  const apparentElevation = elevation + refr / 3600.0;

  // Azimuth calculation (clockwise from North: 0 = N, 90 = E, 180 = S, 270 = W)
  const sinZenith = Math.sin(zenith * TO_RAD);
  let azimuth: number;
  if (Math.abs(sinZenith) < 1e-6) {
    azimuth = ha > 0 ? 180.0 : 0.0;
  } else {
    let cosAz =
      (Math.sin(latRad) * Math.cos(zenith * TO_RAD) - Math.sin(decRad)) /
      (Math.cos(latRad) * sinZenith);
    cosAz = Math.max(-1.0, Math.min(1.0, cosAz));
    const az = Math.acos(cosAz) * TO_DEG;
    if (ha > 0) {
      azimuth = (az + 180.0) % 360.0;
    } else {
      azimuth = (540.0 - az) % 360.0;
    }
  }

  return {
    azimuth: (azimuth + 360.0) % 360.0,
    elevation: apparentElevation,
  };
}

/**
 * Calculate solar times for a given day (sunrise, solar noon, sunset, evening golden hour)
 * based on the NOAA Solar Calculator.
 *
 * @param date Date for the day (UTC date components used)
 * @param lat Latitude in decimal degrees
 * @param lon Longitude in decimal degrees
 */
export function sunTimes(date: Date, lat: number, lon: number): SunTimes {
  const noonUTC = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate(), 12, 0, 0)
  );
  const jc = getJulianCentury(noonUTC);
  const { dec, eqTime } = solarConstants(jc);

  // Solar noon in minutes from 00:00 UTC
  const solNoonMin = 720.0 - 4.0 * lon - eqTime;

  const latRad = lat * TO_RAD;
  const decRad = dec * TO_RAD;

  // Sunrise / Sunset: solar zenith 90.8333° (0.8333° accounts for refraction + sun radius)
  let cosHa =
    (Math.cos(90.8333 * TO_RAD) - Math.sin(latRad) * Math.sin(decRad)) /
    (Math.cos(latRad) * Math.cos(decRad));
  cosHa = Math.max(-1.0, Math.min(1.0, cosHa));
  const ha = Math.acos(cosHa) * TO_DEG;

  const sunriseMin = solNoonMin - ha * 4.0;
  const sunsetMin = solNoonMin + ha * 4.0;

  // Golden hour: solar elevation ≈ 6° (zenith 84°)
  let cosHaGh =
    (Math.cos(84.0 * TO_RAD) - Math.sin(latRad) * Math.sin(decRad)) /
    (Math.cos(latRad) * Math.cos(decRad));
  cosHaGh = Math.max(-1.0, Math.min(1.0, cosHaGh));
  const haGh = Math.acos(cosHaGh) * TO_DEG;
  const goldenHourMin = solNoonMin + haGh * 4.0;

  const baseMs = Date.UTC(
    date.getUTCFullYear(),
    date.getUTCMonth(),
    date.getUTCDate(),
    0,
    0,
    0
  );

  return {
    solarNoon: new Date(baseMs + solNoonMin * 60000.0),
    sunrise: new Date(baseMs + sunriseMin * 60000.0),
    sunset: new Date(baseMs + sunsetMin * 60000.0),
    goldenHour: new Date(baseMs + goldenHourMin * 60000.0),
  };
}

/**
 * Compute the 3D unit direction vector towards the sun in Three.js coordinate space,
 * adjusted for the project's true north orientation.
 *
 * Three.js coordinate conventions:
 * +Y = Up
 * +X = East
 * -Z = North
 *
 * @param elevationDeg Solar elevation in degrees
 * @param azimuthDeg Solar azimuth in degrees (0 = N, 90 = E, 180 = S, 270 = W)
 * @param trueNorthDeg Project true north orientation angle in degrees clockwise from -Z
 */
export function sunDirection(
  elevationDeg: number,
  azimuthDeg: number,
  trueNorthDeg: number = 0.0
): THREE.Vector3 {
  const elevRad = elevationDeg * TO_RAD;
  const effAzimuthRad = (azimuthDeg - trueNorthDeg) * TO_RAD;
  const cosElev = Math.cos(elevRad);

  const x = cosElev * Math.sin(effAzimuthRad);
  const y = Math.sin(elevRad);
  const z = -cosElev * Math.cos(effAzimuthRad);

  return new THREE.Vector3(x, y, z).normalize();
}

/** Clock offset from UTC at a place, in whole hours: UTC+4 in the UAE, else from the longitude (no summer time). */
export function clockOffsetHours(lat: number, lon: number): number {
  return lat > 22 && lat < 27 && lon > 51 && lon < 57 ? 4 : Math.round(lon / 15);
}

export function clockLabel(lat: number, lon: number): string {
  const h = clockOffsetHours(lat, lon);
  return h === 4 ? "Dubai UTC+4" : `local, UTC${h < 0 ? "\u2212" : "+"}${Math.abs(h)}`;
}
