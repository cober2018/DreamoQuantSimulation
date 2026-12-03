// 来源：eldoraui · blur-fade · https://github.com/karthikmudunuri/eldoraui（MIT，保留原作者版权）。经 ts.leess.fun 效果库选用；本文件改了导入路径和配色，
// 并按「减弱动态效果」改成只淡入（ZW-1：MotionConfig 管不到 blur 滤镜），layout 位移另给时长曲线（ZW-7），其余逻辑保持原样。
import { useRef } from "react"
import { useReducedMotionLive } from "@/lib/motion"
import {
  AnimatePresence,
  motion,
  MotionProps,
  useInView,
  UseInViewOptions,
  Variants,
} from "motion/react"

type MarginType = UseInViewOptions["margin"]

interface BlurFadeProps extends MotionProps {
  children: React.ReactNode
  className?: string
  variant?: {
    hidden: { y: number }
    visible: { y: number }
  }
  duration?: number
  delay?: number
  offset?: number
  direction?: "up" | "down" | "left" | "right"
  inView?: boolean
  inViewMargin?: MarginType
  blur?: string
}

export function BlurFade({
  children,
  className,
  variant,
  duration = 0.4,
  delay = 0,
  offset = 6,
  direction = "down",
  inView = false,
  inViewMargin = "-50px",
  blur = "6px",
  ...props
}: BlurFadeProps) {
  const ref = useRef(null)
  const inViewResult = useInView(ref, { once: true, margin: inViewMargin })
  const isInView = !inView || inViewResult
  const reduced = useReducedMotionLive()   // ZW-9：实时跟随系统设置
  if (reduced) {
    offset = 0
    blur = "0px"
    duration = 0.15
  }
  const defaultVariants: Variants = {
    hidden: {
      [direction === "left" || direction === "right" ? "x" : "y"]:
        direction === "right" || direction === "down" ? -offset : offset,
      opacity: 0,
      filter: `blur(${blur})`,
    },
    visible: {
      [direction === "left" || direction === "right" ? "x" : "y"]: 0,
      opacity: 1,
      filter: `blur(0px)`,
    },
  }
  const combinedVariants = variant || defaultVariants
  return (
    <AnimatePresence>
      <motion.div
        ref={ref}
        initial="hidden"
        animate={isInView ? "visible" : "hidden"}
        exit="hidden"
        variants={combinedVariants}
        transition={{
          delay: 0.04 + delay,
          duration,
          ease: "easeOut",
          // ZW-7：带 layout 时，位置变化用自己的时长曲线，不继承进场的延迟和时长
          layout: { duration: reduced ? 0 : 0.28, ease: "easeInOut" },
        }}
        className={className}
        {...props}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  )
}
