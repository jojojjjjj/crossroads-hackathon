import React from 'react'
import {
  AbsoluteFill,
  Composition,
  registerRoot,
  useCurrentFrame,
  staticFile,
  OffthreadVideo,
  Img,
  Audio,
} from 'remotion'
import data from '../evaluation.json'
import cast from './cast.json'
const paper = '#FCF9F1',
  ink = '#151D19',
  green = '#365F51',
  mint = '#ACD8BB',
  gold = '#EDC488'
const clamp = (x) => Math.max(0, Math.min(1, x)),
  smooth = (x) => 1 - (1 - clamp(x)) ** 3
const abs = (x, y, style = {}) => ({
  position: 'absolute',
  left: x,
  top: y,
  ...style,
})
const serif = 'Baskerville, Georgia, serif',
  mono = 'Menlo, monospace'
const Mark = ({ children, x = 108, y = 88, color = green }) => (
  <div
    style={abs(x, y, {
      fontSize: 27,
      letterSpacing: 4,
      fontWeight: 600,
      color,
      textTransform: 'uppercase',
    })}
  >
    {children}
  </div>
)
const Title = ({ x = 105, y = 155, size = 88, children, style }) => (
  <div
    style={abs(x, y, {
      fontSize: size,
      lineHeight: 1.09,
      letterSpacing: -size * 0.043,
      fontWeight: 550,
      ...style,
    })}
  >
    {children}
  </div>
)
const Foot = ({ children, color = green }) => (
  <div style={abs(108, 967, { fontSize: 25, color, fontWeight: 500 })}>
    {children}
  </div>
)
const Move = ({ t, children, delay = 0 }) => {
  let k = smooth((t - delay) / 0.65)
  return (
    <AbsoluteFill
      style={{ opacity: k, transform: 'translateY(' + 18 * (1 - k) + 'px)' }}
    >
      {children}
    </AbsoluteFill>
  )
}
const Clip = ({ file, style = {}, start = 0 }) => (
  <OffthreadVideo
    muted
    startFrom={start}
    src={staticFile(file)}
    style={{ width: 1920, ...style }}
  />
)
const Still = ({ file, style = {} }) =>
  typeof FAST !== 'undefined' ? (
    <img src={'../assets/' + file} style={{ width: 1920, ...style }} />
  ) : (
    <Img src={staticFile(file)} style={{ width: 1920, ...style }} />
  )
function Intro({ t }) {
  return (
    <AbsoluteFill>
      <Clip file="atlas/opening.mp4" />
      <AbsoluteFill
        style={{
          background:
            'linear-gradient(90deg,rgba(10,20,14,.94),rgba(10,20,14,.78) 51%,transparent 85%)',
          opacity: 1 - clamp((t - 6.8) / 0.95),
        }}
      />
      <AbsoluteFill
        style={{ color: paper, opacity: 1 - clamp((t - 6.7) / 0.7) }}
      >
        <Mark y={307} color={gold}>
          Crossroads
        </Mark>
        <Move t={t}>
          <Title y={390} size={114}>
            What if the answer
          </Title>
        </Move>
        <Move t={t} delay={1.7}>
          <Title
            y={523}
            size={116}
            style={{
              fontFamily: serif,
              fontStyle: 'italic',
              fontWeight: 400,
              letterSpacing: -3,
            }}
          >
            is in another field?
          </Title>
        </Move>
      </AbsoluteFill>
    </AbsoluteFill>
  )
}
function Tech({ t }) {
  const lines = cast
    .filter(([s]) => s <= t - 0.65)
    .map((x) => x[2])
    .join('')
    .split(/\r?\n/)
  return t < 10 ? (
    <AbsoluteFill style={{ background: ink, color: paper }}>
      <Mark color={mint}>Relate by Neo4j / CLI 1.1.0 · Crossroads 0.3.2</Mark>
      <Title size={65} y={148}>
        Query the local graph behind this paper.
      </Title>
      <div
        style={abs(108, 275, {
          fontFamily: mono,
          fontSize: 31,
          lineHeight: '37px',
          whiteSpace: 'pre',
        })}
      >
        {lines.map((l, i) => (
          <div
            key={i}
            style={{
              color: l.includes('Theorem') ? gold : i < 7 ? mint : paper,
            }}
          >
            {l}
          </div>
        ))}
      </div>
      <Foot color={gold}>Recorded query / pilot.rl · SOCIAL-0001</Foot>
    </AbsoluteFill>
  ) : (
    <AbsoluteFill style={{ background: paper }}>
      <Still file="design/diagram.png" />
      <div
        style={abs(0, 298, {
          width: 1920,
          height: 600,
          background: paper,
          transform: 'translateX(' + 1920 * smooth((t - 10) / 2.6) + 'px)',
        })}
      />
      <AbsoluteFill
        style={{
          background: ink,
          color: paper,
          opacity: clamp((t - 15.1) / 0.45),
        }}
      >
        <Mark color={mint}>Cross-disciplinary library / 0.3.2</Mark>
        <Title y={340} size={92}>
          These links stay within a paper.
        </Title>
        <Title
          y={504}
          size={74}
          style={{
            color: gold,
            fontFamily: serif,
            fontStyle: 'italic',
            fontWeight: 400,
            letterSpacing: -1,
          }}
        >
          A link across fields is a hypothesis to test.
        </Title>
        <Foot color={mint}>
          0 reviewed cross-paper method relationships in this release
        </Foot>
      </AbsoluteFill>
    </AbsoluteFill>
  )
}
function Evaluation({ t }) {
  const item = data.case
  return (
    <AbsoluteFill>
      <Mark>Formal benchmark / Stopped before scoring</Mark>
      {t < 15 ? (
        <>
          <Title size={94}>
            {data.sealed} of {data.planned} conversations sealed
          </Title>
          <Title
            size={43}
            y={301}
            style={{ fontWeight: 400, letterSpacing: -0.8 }}
          >
            {data.tasks} questions × {data.arms.length} workflows ×{' '}
            {data.repeats} runs
          </Title>
          {[0, 6, 12, 18, 24].map((n) => (
            <div
              key={n}
              style={abs(736 + n * 38, 446, {
                height: 365,
                borderLeft: '2px solid #d6d8ce',
              })}
            >
              <span
                style={abs(-19, -48, {
                  fontSize: 29,
                  width: 38,
                  textAlign: 'center',
                })}
              >
                {n}
              </span>
            </div>
          ))}
          {data.arms.map(({ id, label, sealed, planned }, i) => (
            <div
              key={id}
              style={abs(108, 475 + i * 121, {
                fontSize: 42,
                width: 1700,
                height: 65,
              })}
            >
              <b style={{ color: green, marginRight: 32 }}>{id}</b>
              {label}
              <div
                style={abs(628, 4, {
                  height: 45,
                  background: green,
                  width: 38 * sealed * smooth((t - 1 - i * 0.16) / 1.4),
                })}
              />
              <b style={abs(1585, 0, { fontSize: 38, whiteSpace: 'nowrap' })}>
                {sealed} / {planned}
              </b>
            </div>
          ))}
          <Title
            y={830}
            size={40}
            style={{ fontWeight: 400, letterSpacing: -0.6, color: green }}
          >
            {t >= 10.5
              ? data.successfulRelateQueriesFinalSealedC +
                ' successful Relate queries across the ' +
                data.arms[2].sealed +
                ' sealed Crossroads runs'
              : t < 6
                ? 'Sealed conversations per workflow  ·  Records locked for review'
                : data.interrupted +
                  ' interrupted   /   ' +
                  data.unstarted +
                  ' never started   /   ' +
                  data.graded +
                  ' graded'}
          </Title>
        </>
      ) : (
        <>
          <Mark y={221}>{item.id} / Height profiles</Mark>
          <Title y={291} size={84}>
            {item.question.split(' without ')[0]}
            <br />
            without {item.question.split(' without ')[1]}
          </Title>
          <svg width="530" height="310" style={abs(1280, 203)}>
            <text
              x="12"
              y="40"
              fontFamily="Helvetica Neue"
              fontSize={28}
              fill={green}
            >
              Illustrative profile
            </text>
            <path
              d="M14 250H115L128 91L141 250H278V169H500"
              stroke={green}
              strokeWidth={6}
              fill="none"
              strokeLinejoin="round"
              pathLength="1"
              strokeDasharray="1"
              strokeDashoffset={1 - smooth((t - 15) / 2.1)}
            />
            <g fill={green} fontSize={27} opacity={smooth((t - 16.3) / 0.5)}>
              <text x={158} y={110}>
                Spike
              </text>
              <text x={334} y={140}>
                Step
              </text>
            </g>
          </svg>
          {data.arms.map(({ id, label }, i) => (
            <div
              key={id}
              style={abs(108 + i * 579, 604, {
                width: 543,
                borderTop: '3px solid ' + green,
                paddingTop: 25,
                fontSize: 35,
              })}
            >
              {id}　{label}
              <div
                style={{
                  fontSize: 58,
                  fontWeight: 500,
                  color: green,
                  marginTop: 24,
                }}
              >
                {item.sealed[i]} / {data.repeats} sealed
              </div>
            </div>
          ))}
          <Move t={t - 20}>
            <Title y={843} size={43}>
              No grades. No ranking.
            </Title>
          </Move>
        </>
      )}
      <Foot>
        {data.source}
        {t >= 15
          ? '   /   First task ID with all runs sealed'
          : '   /   B and C use library ' + data.library}
      </Foot>
    </AbsoluteFill>
  )
}
function End({ t }) {
  return (
    <AbsoluteFill
      style={{ background: ink, color: paper, textAlign: 'center' }}
    >
      <Move t={t}>
        <div
          style={{
            fontFamily: serif,
            fontSize: 177,
            letterSpacing: -5,
            marginTop: 310,
          }}
        >
          Crossroads
        </div>
        <div
          style={{
            fontSize: 51,
            color: mint,
            letterSpacing: -1.2,
            marginTop: 28,
          }}
        >
          Trace the evidence. Design the next test.
        </div>
        <div
          style={{
            fontSize: 32,
            position: 'absolute',
            width: '100%',
            bottom: 116,
          }}
        >
          github.com/jojojjjjj/research-crossroads
        </div>
      </Move>
    </AbsoluteFill>
  )
}
function Caption({ text, source, t }) {
  return (
    <AbsoluteFill
      style={{
        background:
          'linear-gradient(transparent 61%,rgba(10,19,14,.91) 81%,#0f1814)',
        color: paper,
      }}
    >
      <Move t={t}>
        <Title size={55} y={855} style={{ letterSpacing: -1 }}>
          {text}
        </Title>
        <Foot color={gold}>{source}</Foot>
      </Move>
    </AbsoluteFill>
  )
}
function Overview({ t }) {
  return (
    <AbsoluteFill>
      <Clip file="atlas/opening.mp4" />
      {t < 13.66 ? (
        <Caption
          text="Explore 10,080 papers across eight research areas."
          source="Crossroads   /   Cross-disciplinary library 0.3.2   ·   268 papers with reviewed evidence"
          t={t - 8}
        />
      ) : (
        <Caption
          text="Open a building to see a paper’s methods and findings."
          source="Research Atlas   /   SOCIAL-0001   ·   Loading time cut"
          t={t - 13.66}
        />
      )}
    </AbsoluteFill>
  )
}
import report from './report.json'
import { Sequence } from 'remotion'
function Recorded({ t, start, name, file, style }) {
  if (typeof FAST !== 'undefined')
    return (
      <img
        src={
          '../.temp/' +
          name +
          Math.min(name === 'host' ? 179 : 63, Math.round((t - start) * 30)) +
          '.jpg'
        }
        style={{ width: 1920, ...style }}
      />
    )
  return (
    <Sequence from={start * 30} layout="none">
      <Clip file={file} style={style} />
    </Sequence>
  )
}
function Case({ t }) {
  if (t < 48)
    return (
      <AbsoluteFill style={{ background: '#161D19', color: paper }}>
        <Mark color={mint}>
          Illustrative case / Codex CLI · Research Transfer
        </Mark>
        <Move t={t - 40}>
          <Title y={202} size={91}>
            Could flashcards teach us
            <br />
            when to stand up?
          </Title>
        </Move>
        {t >= 42 && (
          <Recorded
            t={t}
            start={42}
            file="host/input.mp4"
            name="host"
            style={abs(0, 475)}
          />
        )}
        <Foot color={gold}>
          Two papers selected for this example / Separate from the benchmark
        </Foot>
      </AbsoluteFill>
    )
  if (t < 65) {
    const bio = t < 57,
      reader = t >= 61 || (bio && t >= 53)
    const shot = bio
      ? t < 50
        ? 'search'
        : t < 51.5
          ? 'building'
          : t < 53
            ? 'paper'
            : 'reader'
      : t < 59
        ? 'methods'
        : t < 61
          ? 'passage'
          : 'reader'
    const caption = bio
      ? t < 53
        ? 'SMArT Work used a vibrating cushion to prompt breaks.'
        : 'A posture monitor tracked time spent sitting.'
      : t < 61
        ? 'Now look at the flashcard scheduling rule.'
        : 'As predicted recall falls, the model calls for more reviews.'
    const source = bio
      ? 'BIOMED-0011   /   BMJ   ·   Methods   /   ' +
        (reader
          ? 'Primary outcome, instrumentation'
          : 'Individual and group strategies')
      : 'SOCIAL-0001   /   PNAS   ·   MEMORIZE   /   Theorem 3, equation 9'
    const scale = reader ? 1 + 0.55 * smooth((t - (bio ? 53 : 61)) / 1.5) : 1
    return (
      <AbsoluteFill>
        {t < 50 ? (
          <Recorded t={t} start={48} file="atlas/biomed.mp4" name="bio" />
        ) : (
          <Still
            file={'atlas/' + (bio ? 'biomed' : 'social') + '-' + shot + '.png'}
            style={{
              transform: 'scale(' + scale + ')',
              transformOrigin: '93% 64%',
            }}
          />
        )}
        <Caption
          text={caption}
          source={source}
          t={t - (bio ? (reader ? 53 : 48) : reader ? 61 : 57)}
        />
      </AbsoluteFill>
    )
  }
  if (t < 75)
    return (
      <AbsoluteFill style={{ background: ink, color: paper }}>
        <Mark color={mint}>Proposed test / Illustrative timing</Mark>
        <Title y={180} size={78}>
          Same number of reminders. New timing.
        </Title>
        <Title
          y={310}
          size={47}
          style={{ fontWeight: 400, letterSpacing: -0.5, color: mint }}
        >
          Use past breaks to target times when standing seems least likely.
        </Title>
        {['Fixed', 'Adaptive'].map((label, row) => (
          <div key={row} style={abs(104, 512 + row * 205, { fontSize: 53 })}>
            {label}
            {[0, 1, 2].map((i) => {
              const k = smooth((t - 65.5 - i * 0.3) / 0.8),
                d = smooth((t - 68.4 - i * 0.33) / 1.45)
              const cx = 210 + (row ? [92, -104, 60][i] * d : 0)
              return (
                <svg
                  key={i}
                  width="430"
                  height="150"
                  style={abs(345 + i * 456, -42)}
                >
                  <path
                    d="M10 45V105 M10 75H410 M410 45V105"
                    stroke="#8d9e90"
                    strokeWidth="3"
                    fill="none"
                  />
                  <circle cx={cx} cy={75} r={k * 19} fill={row ? gold : mint} />
                  {row === 1 && (
                    <circle
                      cx={cx}
                      cy={75}
                      r={25 + 45 * d}
                      stroke={gold}
                      strokeWidth={2}
                      fill="none"
                      opacity={k * (1 - d)}
                    />
                  )}
                </svg>
              )
            })}
          </div>
        ))}
        <Foot color={gold}>
          One prompt per work block / Dots mark proposed reminder times
        </Foot>
      </AbsoluteFill>
    )
  return (
    <AbsoluteFill>
      <Mark>Research Transfer / Saved report excerpts</Mark>
      <Title y={162} size={83}>
        The next test
      </Title>
      {report.slice(2).map(([label, value], i) => (
        <div
          key={i}
          style={abs(108, [370, 650][i], {
            width: 1704,
            borderTop: '2px solid #b9c5ba',
            paddingTop: 23,
            display: 'flex',
            fontSize: 52,
            lineHeight: 1.21,
            color: i === 1 ? '#824820' : green,
            opacity: smooth((t - 75 - i * 5) / 0.55),
          })}
        >
          <b style={{ minWidth: 465, fontSize: 42 }}>{label}</b>
          <div style={{ color: ink, maxWidth: 1210 }}>{value}</div>
        </div>
      ))}
      <Foot>Partial report / Separate Skill run · No trial results</Foot>
    </AbsoluteFill>
  )
}
function Frame({ t }) {
  return (
    <AbsoluteFill
      style={{
        backgroundColor: paper,
        color: ink,
        fontFamily: 'Helvetica Neue, Arial, sans-serif',
        overflow: 'hidden',
      }}
    >
      {t < 8 ? (
        <Intro t={t} />
      ) : t < 20 ? (
        <Overview t={t} />
      ) : t < 40 ? (
        <Tech t={t - 20} />
      ) : t < 85 ? (
        <Case t={t} />
      ) : t < 110 ? (
        <Evaluation t={t - 85} />
      ) : (
        <End t={t - 110} />
      )}
    </AbsoluteFill>
  )
}
function Film() {
  return (
    <>
      <Frame t={useCurrentFrame() / 30} />
      <Audio src={staticFile('music/score.wav')} volume={1.33352} />
    </>
  )
}
if (typeof FAST === 'undefined')
  registerRoot(() => (
    <Composition
      id="Crossroads"
      component={Film}
      durationInFrames={3450}
      width={1920}
      height={1080}
      fps={30}
    />
  ))
export { Frame }
