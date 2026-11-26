import React from 'react';
import { OrbitLogo } from './Brand';

/** Kept for older imports: renders the Orbit logo at the requested size. */
export default function StatBallLogo({ size = 24, alt }) {
  return <OrbitLogo size={size} title={alt} />;
}
